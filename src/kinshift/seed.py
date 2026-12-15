"""The demo agency: invented people only.

About 40 caregivers, 25 clients and a week of shifts. Names are common first
names with a single initial, and the phone numbers start with 00000, which no
real Indian mobile number does.
"""

import random
from datetime import datetime, time, timedelta
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from kinshift import clock
from kinshift.db import to_json

AGENCY_NAME = "Demo Home Care"
TIMEZONE = ZoneInfo("Asia/Kolkata")
DAYS = 7

CAREGIVER_NAMES = [
    "Sunita", "Meena", "Rekha", "Kavita", "Anita", "Pooja", "Geeta", "Lakshmi", "Shanti",
    "Radha", "Suman", "Mamta", "Asha", "Nirmala", "Savita", "Kiran", "Usha", "Seema",
    "Babita", "Sarita", "Manju", "Pushpa", "Rani", "Sangeeta", "Vimla", "Renu", "Kamla",
    "Neelam", "Jyoti", "Archana", "Ramesh", "Suresh", "Mahesh", "Dinesh", "Rajesh",
    "Mukesh", "Naresh", "Ganesh", "Umesh", "Yogesh",
]
CLIENT_NAMES = [
    "Mr Sharma", "Mrs Gupta", "Mr Verma", "Mrs Kapoor", "Mr Mehta", "Mrs Arora", "Mr Bhatia",
    "Mrs Malhotra", "Mr Chopra", "Mrs Sethi", "Mr Khanna", "Mrs Bajaj", "Mr Sinha",
    "Mrs Tandon", "Mr Goel", "Mrs Saxena", "Mr Rastogi", "Mrs Mathur", "Mr Jain",
    "Mrs Agarwal", "Mr Bansal", "Mrs Mittal", "Mr Dua", "Mrs Sood", "Mr Vohra",
]
FAMILY_NAMES = [
    "Amit", "Priya", "Rohit", "Neha", "Vikram", "Anjali", "Karan", "Sneha", "Arjun",
    "Divya", "Nikhil", "Shreya", "Varun", "Ritu", "Gaurav", "Tanvi", "Sahil", "Isha",
    "Manish", "Aditi", "Kunal", "Megha", "Tarun", "Nidhi", "Ankit",
]
# Gurugram areas and their pin codes.
AREAS = [
    ("Sector 14", "122001"), ("DLF Phase 2", "122002"), ("Sector 21", "122016"),
    ("Sector 45", "122003"), ("Palam Vihar", "122017"), ("Sector 56", "122011"),
    ("Sohna Road", "122018"), ("Sector 82", "122004"),
]
SKILLS = ["elder care", "post-surgery care", "dementia care", "bedridden care", "infant care"]
LANGUAGES = ["hindi", "hinglish", "hinglish", "english"]


async def seed_demo_agency(conn: AsyncConnection, tenant_id: UUID, *, seed: int = 7,
                           caregivers: int = 40, clients: int = 25, days: int = DAYS) -> dict:
    """Fill a tenant with the demo agency. The caller has already set the tenant.

    Each client has one regular caregiver, so there must be at least as many
    caregivers as clients; the rest are free to cover cancellations.
    """
    if not clients <= caregivers <= len(CAREGIVER_NAMES) or clients > len(CLIENT_NAMES):
        raise ValueError("need clients <= caregivers, within the lists of names")
    rng = random.Random(seed)
    now = await clock.now(conn, tenant_id)
    today = now.astimezone(TIMEZONE).date()
    caregiver_count, client_count = caregivers, clients

    people: list[dict] = [_person(tenant_id, "owner", "Agency owner", 0, rng)]
    caregivers = []
    for index, name in enumerate(CAREGIVER_NAMES[:caregiver_count], start=1):
        female = index <= caregiver_count * 3 // 4
        person = _person(tenant_id, "caregiver", f"{name} {chr(64 + rng.randint(1, 26))}.",
                         index, rng)
        person["attrs"] = to_json({
            "gender": "female" if female else "male",
            "skills": rng.sample(SKILLS, k=rng.randint(1, 3)),
            "shift_types": rng.choice([["day"], ["night"], ["day", "night"]]),
            "reliability": round(rng.uniform(0.6, 0.98), 2),
            "urgent_offers": rng.random() < 0.5,
        })
        caregivers.append(person)
    people += caregivers

    clients, shifts = [], []
    for index, name in enumerate(CLIENT_NAMES[:client_count]):
        family = _person(tenant_id, "family", FAMILY_NAMES[index], 100 + index, rng)
        people.append(family)
        area, pincode = rng.choice(AREAS)
        night = index % 2 == 0
        client = {
            "id": uuid4(), "t": tenant_id, "name": name, "pincode": pincode,
            "family_id": family["id"],
            "prefs": to_json({
                "area": area,
                "shift_type": "night" if night else "day",
                "caregiver_gender": rng.choice(["female", "female", "any"]),
            }),
        }
        clients.append(client)

        # Each client has one regular caregiver, so nobody is double-booked and
        # fifteen caregivers stay free to cover cancellations.
        regular = caregivers[index]
        for day in range(days):
            start_time = time(20, 0) if night else time(8, 0)
            starts = datetime.combine(today + timedelta(days=day), start_time, TIMEZONE)
            ends = starts + timedelta(hours=12)
            # A shift that began before the agency was set up is already under
            # way, or over; it must not be treated as a no-show.
            status = "completed" if ends <= now else "checked_in" if starts <= now else "scheduled"
            shifts.append({
                "id": uuid4(), "t": tenant_id, "client_id": client["id"],
                "caregiver_id": regular["id"], "starts_at": starts, "ends_at": ends,
                "status": status, "checked_in_at": starts if status != "scheduled" else None,
            })

    await conn.execute(
        text(
            "INSERT INTO people (id, tenant_id, role, name, phone, language, pincode, attrs) "
            "VALUES (:id, :t, :role, :name, :phone, :language, :pincode, CAST(:attrs AS jsonb))"
        ),
        people,
    )
    await conn.execute(
        text(
            "INSERT INTO clients (id, tenant_id, name, pincode, family_id, prefs) "
            "VALUES (:id, :t, :name, :pincode, :family_id, CAST(:prefs AS jsonb))"
        ),
        clients,
    )
    await conn.execute(
        text(
            "INSERT INTO shifts (id, tenant_id, client_id, caregiver_id, starts_at, ends_at, "
            "status, checked_in_at) VALUES (:id, :t, :client_id, :caregiver_id, :starts_at, "
            ":ends_at, :status, :checked_in_at)"
        ),
        shifts,
    )
    return {"caregivers": len(caregivers), "clients": len(clients), "shifts": len(shifts)}


def _person(tenant_id: UUID, role: str, name: str, number: int, rng: random.Random) -> dict:
    _, pincode = rng.choice(AREAS)
    return {
        "id": uuid4(), "t": tenant_id, "role": role, "name": name,
        "phone": f"+91 00000 {number:05d}",
        "language": rng.choice(LANGUAGES), "pincode": pincode, "attrs": "{}",
    }
