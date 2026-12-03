from __future__ import annotations

from sqlalchemy import select

from app.db.session import get_factory
from app.models.entities import Extension, QueueSpec
from app.services.ivr_engine import get_ivr_engine
from app.services.presence import get_presence
from app.services.queue_policy import get_queue_policy


async def seed_defaults() -> None:
    factory = get_factory()
    async with factory() as session:
        for ext, name in (("801", "Alice"), ("802", "Bob")):
            result = await session.execute(select(Extension).where(Extension.extension == ext))
            row = result.scalar_one_or_none()
            if row is None:
                session.add(
                    Extension(
                        extension=ext,
                        display_name=name,
                        sip_password=ext,
                        email=f"{name.lower()}@example.com",
                    )
                )
            get_presence().ensure(ext)

        result = await session.execute(select(QueueSpec).where(QueueSpec.name == "support"))
        if result.scalar_one_or_none() is None:
            session.add(
                QueueSpec(name="support", mode="parallel", members="801,802", wait_timeout_secs=20)
            )
        await session.commit()

    get_queue_policy().set_queue("support", ["801", "802"], mode="parallel")

    # Demo IVR script
    get_ivr_engine().load_dict(
        "main",
        {
            "sequence": [
                {"type": "play", "file": "demo-greeting", "listen": True},
                {"type": "queue", "queue": "support", "max_wait_secs": 60},
            ],
            "keypresses": [
                {"digit": "1", "dest_type": "queue", "dest": "support"},
                {"digit": "0", "dest_type": "SIP", "dest": "801"},
                {"digit": "*", "dest_type": "repeat", "dest": "0"},
            ],
            "calendars": {
                "business": {
                    "timezone": "America/Chicago",
                    "rules": [
                        {
                            "kind": "weekdays",
                            "weekdays": [0, 1, 2, 3, 4],
                            "time_start": "09:00",
                            "time_end": "17:00",
                            "destination": "continue",
                        }
                    ],
                }
            },
        },
    )
