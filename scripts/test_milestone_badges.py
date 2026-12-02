"""
End-to-end test for the milestone-badges hook against the real DB.

Tests:
  1. Day 5: 5 consecutive submission days.
  2. Idempotency: running the check again awards nothing.
  3. Day 10: 10 consecutive submission days.
  4. Day 20: 20 consecutive submission days.
  5. Day 30: 30 distinct submission days.

WARNING:
  Uses the real database and a fake Discord user ID.
  Only run when the event window includes the test dates.

Usage:
    uv run --python 3.12 scripts/test_milestone_badges.py
    uv run --python 3.12 scripts/test_milestone_badges.py --keep
"""

import sys
import os
from datetime import timedelta

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config  # noqa: F401
from db.db import connect_to_database
from db.badges import (
    check_and_award_milestones,
    list_user_badges,
    count_distinct_submission_days,
)
from utils.event_window import get_event_window


FAKE_USER_ID = 999999999999999999
FAKE_STUDENT_ID = "STU_TEST_MILESTONE"


def _setup_fake_student(conn):
    """Create a fake student row for milestone testing."""
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO student_list_2024
                (stu_id, name, discord_user_id, q1, q2, q3,
                 all_solved, total_solved)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                FAKE_STUDENT_ID,
                "Milestone Test User",
                FAKE_USER_ID,
                [], [], [], [], 0,
            ),
        )
    conn.commit()


def _insert_fake_accepted_days(conn, day_numbers):
    """Simulate accepted submissions recorded in the student's day arrays."""
    with conn.cursor() as cur:
        for day in day_numbers:
            cur.execute(
                """
                UPDATE student_list_2024
                SET q1 = array_append(q1, %s)
                WHERE discord_user_id = %s
                """,
                (str(day), FAKE_USER_ID),
            )
    conn.commit()


def _insert_fake_logs(conn, days_offsets):
    """Insert one valid log for each day offset from event start."""
    start_utc, _ = get_event_window()

    with conn.cursor() as cur:
        for offset in days_offsets:
            ts = start_utc + timedelta(days=offset, hours=12)
            cur.execute(
                """
                INSERT INTO participation_logs
                    (message, discord_user_id, discord_message_id, sent_at, in_text_valid)
                VALUES (%s, %s, %s, %s, 1)
                """,
                (f"fake test log day{offset}", FAKE_USER_ID, ts.timestamp(), ts),
            )
    conn.commit()


def _cleanup(conn):
    with conn.cursor() as cur:
        cur.execute(
            "DELETE FROM user_badges WHERE discord_user_id = %s",
            (FAKE_USER_ID,),
        )
        cur.execute(
            "DELETE FROM participation_logs WHERE discord_user_id = %s",
            (FAKE_USER_ID,),
        )
        cur.execute(
            "DELETE FROM student_list_2024 WHERE discord_user_id = %s",
            (FAKE_USER_ID,),
        )
    conn.commit()


def _assert_awarded(expected_key):
    awarded = check_and_award_milestones(FAKE_USER_ID)
    keys = [badge["key"] for badge in awarded]
    print(f"Newly awarded: {keys} (expected ['{expected_key}'])")
    assert keys == [expected_key], f"Expected {expected_key}, got {keys}"


def main():
    keep = "--keep" in sys.argv

    start_utc, end_utc = get_event_window()
    print(f"Event window: {start_utc.date()} -> {end_utc.date()}")

    if start_utc.date() > __import__("datetime").datetime.now(start_utc.tzinfo).date():
        print("Event has not started yet. Test aborted without connecting to DB.")
        return 1

    conn = connect_to_database()
    if not conn:
        print("Could not connect to DB")
        return 1

    print(f"Fake user id: {FAKE_USER_ID}")

    try:
        _cleanup(conn)
        _setup_fake_student(conn)

        # Phase 1: Day 5
        print("\n--- Phase 1: 5 consecutive days ---")
        _insert_fake_logs(conn, range(5))
        _insert_fake_accepted_days(conn, range(1, 6))
        assert count_distinct_submission_days(
            FAKE_USER_ID, start_utc, end_utc, conn=conn
        ) == 5
        _assert_awarded("day5_done")

        # Phase 2: Idempotency
        print("\n--- Phase 2: idempotency ---")
        awarded = check_and_award_milestones(FAKE_USER_ID)
        assert awarded == [], f"Expected no new badges, got {awarded}"

        # Phase 3: Day 10
        print("\n--- Phase 3: 10 consecutive days ---")
        _insert_fake_logs(conn, range(5, 10))
        _insert_fake_accepted_days(conn, range(6, 11))
        _assert_awarded("day10_done")

        # Phase 4: Day 20
        print("\n--- Phase 4: 20 consecutive days ---")
        _insert_fake_logs(conn, range(10, 20))
        _insert_fake_accepted_days(conn, range(11, 21))
        _assert_awarded("day20_done")

        # Phase 5: Day 30
        print("\n--- Phase 5: 30 distinct days ---")
        _insert_fake_logs(conn, range(20, 30))
        _insert_fake_accepted_days(conn, range(21, 31))
        _assert_awarded("day30_done")

        print("\n--- Final badges on file ---")
        for badge in list_user_badges(FAKE_USER_ID):
            print(f"  {badge['key']:24} {badge['name']}")

        print("\nAll milestone assertions passed.")
        return 0

    finally:
        if not keep:
            print("\n--- Cleaning up fake user's rows ---")
            _cleanup(conn)
        else:
            print("\n--keep flag set; rows left in DB.")
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
