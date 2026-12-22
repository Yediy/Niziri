from uuid import uuid4

import pytest

from private_photo_smoke import ERASURE_FIXTURE_CLOCK_SQL


@pytest.mark.asyncio
async def test_clock_ages_only_named_fixture_after_two_cleaned_terminal_results(db_pool):
    async def seed(email):
        uid = await db_pool.fetchval(
            "INSERT INTO users (email, password_hash, is_active, deleted_at) VALUES ($1,'unused',false,now()) RETURNING id",
            email,
        )
        await db_pool.execute("INSERT INTO photo_account_erasure(receipt_hash,user_id) VALUES ($1,$2)", uuid4().hex*2, uid)
        return uid

    fixture_email = "qa-erasure-abcdef012345@example.com"
    fixture = await seed(fixture_email)
    unrelated = await seed("qa-erasure-abcdef654321@example.com")

    async def mark_scan(uid, object_key=None):
        return await db_pool.fetchval(
            "INSERT INTO analysis_requests(user_id,request_id,status,image_object_key) "
            "VALUES ($1,$2,'COMPLETED',$3) RETURNING id",
            uid, str(uuid4()), object_key,
        )

    async def age():
        return await db_pool.execute(ERASURE_FIXTURE_CLOCK_SQL.replace(":'fixture_email'", "$1"), fixture_email)

    for _ in range(2):
        await mark_scan(unrelated)
    await mark_scan(fixture)
    assert await age() == "UPDATE 0"

    pending = await mark_scan(fixture, "ephemeral-analysis/synthetic/not-confirmed")
    assert await age() == "UPDATE 0"

    await db_pool.execute("SELECT public.clear_image_reference($1)", pending)
    assert await age() == "UPDATE 1"
    eligible = await db_pool.fetch("SELECT user_id FROM public.ready_photo_erasures()")
    assert [r["user_id"] for r in eligible] == [fixture]
