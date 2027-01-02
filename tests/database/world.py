"""A small Metro Manila for the tests with a database: five cities, each a
rectangle, with a station of every agency, and some citizens in Pasay. All made up.
"""

from __future__ import annotations

import asyncio
import io
import json
import time
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any
from uuid import NAMESPACE_DNS, UUID, uuid4, uuid5

import asyncpg
import httpx
import jwt
from firebase_admin import exceptions, messaging
from PIL import Image

from app.api.routes.reports import finish_reports
from app.integrations.semaphore_sms import SentMessage
from app.main import app
from app.services import fire_broadcast

SECRET = "made-up-for-the-tests-with-a-database-0123456789"

# South, west, north, east.
CITIES = {
    "Pasay": (14.52, 120.98, 14.56, 121.02),
    "Manila": (14.56, 120.98, 14.62, 121.02),
    "Makati": (14.52, 121.02, 14.58, 121.06),
    "Quezon City": (14.62, 121.00, 14.75, 121.12),
    "Valenzuela": (14.68, 120.92, 14.75, 121.00),
}
STATIONS = {
    "bfp": "bfp", "fv": "fire_volunteer", "pnp": "police", "med": "medical", "brgy": "barangay",
}

# In Pasay, 2 km from every other city.
HERE = (14.5378, 121.0014)


def uid(name: str) -> UUID:
    return uuid5(NAMESPACE_DNS, "replit-tests-" + name)


def key(city: str) -> str:
    return city.lower().replace(" ", "")


def photo(colour: str = "red") -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (64, 48), colour).save(buf, "JPEG")
    return buf.getvalue()


# --------------------------------------------------------------------------- #
# The people
# --------------------------------------------------------------------------- #
async def add_organization(
    db: asyncpg.Connection,
    name: str,
    agency: str,
    city: str | None,
    *,
    hub: bool = False,
    practice: bool = False,
) -> UUID:
    await db.execute(
        """
        insert into public.organizations
            (id, name, agency_type, city, is_active, is_central_hub, is_practice)
        values ($1, $2, $3::public.agency_type, $4, true, $5, $6)
        """,
        uid(name), name, agency, city, hub, practice,
    )
    return uid(name)


async def add_person(
    db: asyncpg.Connection,
    name: str,
    role: str = "general_user",
    agency: str | None = None,
    organization: str | None = None,
    *,
    practice: bool = False,
    at: tuple[float, float] | None = None,
    phone: bool = True,
) -> UUID:
    """One person, whose phone's token is ``tok-<name>``."""
    who, lat, lng = uid(name), *(at or (None, None))
    await db.execute(
        "insert into auth.users (id, email) values ($1, $2)", who, f"{name}@example.com"
    )
    await db.execute(
        """
        insert into public.users
            (id, email, full_name, role, agency_type, primary_org_id, is_active, is_practice,
             phone_verified, language, latitude, longitude, location_updated_at)
        values ($1, $2, $3, $4::public.user_role, $5::public.agency_type, $6, true, $7,
                true, 'en', $8, $9, case when $8::float8 is null then null else now() end)
        on conflict (id) do update
           set full_name = excluded.full_name, role = excluded.role,
               agency_type = excluded.agency_type, primary_org_id = excluded.primary_org_id,
               is_practice = excluded.is_practice, phone_verified = true,
               latitude = excluded.latitude, longitude = excluded.longitude,
               location_updated_at = excluded.location_updated_at
        """,
        who, f"{name}@example.com", name, role, agency,
        uid(organization) if organization else None, practice, lat, lng,
    )
    await db.execute(
        "insert into public.user_verifications (user_id, type, status) "
        "values ($1, 'email', 'verified'), ($1, 'phone', 'verified') on conflict do nothing",
        who,
    )
    if phone:
        await db.execute(
            "insert into public.device_tokens (user_id, fcm_token, platform, app_version) "
            "values ($1, $2, 'android', '2.0.16 (116)')",
            who, "tok-" + name,
        )
    return who


async def settle(db: asyncpg.Connection) -> None:
    """Everyone and everything these tests start with."""
    for n, (city, (south, west, north, east)) in enumerate(CITIES.items(), start=1):
        await db.execute(
            """
            insert into public.barangays
                (pcode, psa_name, name, kind, number, city, city_pcode, geom, geom_map)
            select $1, $2, $2, 'numbered', '1', $3, $1,
                   extensions.ST_Multi(extensions.ST_Transform(g, 32651)), extensions.ST_Multi(g)
              from (select extensions.ST_MakeEnvelope($4, $5, $6, $7, 4326) g) x
            """,
            f"PH{n:03d}", f"Barangay {n}", city, west, south, east, north,
        )
        for short, agency in STATIONS.items():
            station = f"{short}-{key(city)}"
            await add_organization(db, station, agency, city)
            await add_person(db, f"{station}.coordinator1", "sub_admin", agency, station)
            await add_person(db, f"{station}.responder1", "response_team", agency, station)
            await add_person(db, f"{station}.admin1", "admin", None, station, phone=False)
    await add_organization(db, "hub", "barangay", None, hub=True)
    await add_person(db, "hub.admin1", "admin", None, "hub", phone=False)
    await add_organization(db, "testing-fv-pasay", "fire_volunteer", "Pasay", practice=True)
    await add_person(
        db, "testing.coordinator1", "sub_admin", "fire_volunteer", "testing-fv-pasay", practice=True
    )
    await add_person(db, "testing.citizen1", practice=True)
    for n in range(1, 7):
        await add_person(db, f"citizen{n}", at=(HERE[0] + 0.005 + n * 0.0001, HERE[1]))


# --------------------------------------------------------------------------- #
# What stands in for the services around the server
# --------------------------------------------------------------------------- #
@dataclass
class Push:
    type: str
    title: str
    body: str
    sound: str | None
    area: str | None
    to: list[str]
    topic: str | None = None


class Phones:
    """Google's part: every alert, and who got it. ``down``: not to be reached;
    ``gone``: phones that took RepLiT off; ``topics``: the lists of phones it keeps."""

    def __init__(self) -> None:
        self.sent: list[Push] = []
        self.down = False
        self.gone: set[str] = set()
        self.topics: dict[str, set[str]] = defaultdict(set)

    def __call__(self, message: Any, app: Any = None) -> Any:
        assert len(message.tokens) <= 500, "Google takes no more at once"
        if self.down:
            return self._answer([exceptions.UnavailableError("down")] * len(message.tokens))
        data = message.data or {}
        took = [t.removeprefix("tok-") for t in message.tokens if t not in self.gone]
        if took:
            self.sent.append(
                Push(
                    data.get("type", ""), message.notification.title, message.notification.body,
                    data.get("sound_category"), data.get("area_id"), took,
                )
            )
        return self._answer(
            [
                messaging.UnregisteredError("gone") if t in self.gone else None
                for t in message.tokens
            ]
        )

    def to_topic(self, message: Any, app: Any = None) -> str:
        """One message for a topic's phones."""
        if self.down:
            raise exceptions.UnavailableError("down")
        data = message.data or {}
        to = sorted(t.removeprefix("tok-") for t in self.topics[message.topic] - self.gone)
        self.sent.append(
            Push(
                data.get("type", ""), message.notification.title, message.notification.body,
                data.get("sound_category"), data.get("area_id"), to, message.topic,
            )
        )
        return "projects/replit-tests/messages/1"

    def join(self, tokens: list[str], topic: str, app: Any = None) -> Any:
        return self._change(tokens, self.topics[topic].add)

    def leave(self, tokens: list[str], topic: str, app: Any = None) -> Any:
        return self._change(tokens, self.topics[topic].discard)

    def _change(self, tokens: list[str], one: Any) -> Any:
        assert 0 < len(tokens) <= 1000, "Google moves no more at once"
        if self.down:
            raise exceptions.UnavailableError("down")
        for token in tokens:
            if token not in self.gone:
                one(token)
        return SimpleNamespace(
            errors=[
                SimpleNamespace(index=n, reason="NOT_FOUND")
                for n, token in enumerate(tokens) if token in self.gone
            ]
        )

    @staticmethod
    def _answer(problems: list[Exception | None]) -> Any:
        return SimpleNamespace(
            success_count=problems.count(None),
            failure_count=len(problems) - problems.count(None),
            responses=[SimpleNamespace(success=p is None, exception=p) for p in problems],
        )

    def heard(self, kind: str = "incident_new", area: str | None = None) -> Counter[str]:
        """Who got an alert of this type, and how often."""
        return Counter(
            name
            for push in self.sent
            if push.type == kind and (area is None or push.area == area)
            for name in push.to
        )

    def stations(self, kind: str = "incident_new") -> set[str]:
        """The stations whose people got it: "bfp-pasay"."""
        return {name.split(".")[0] for name in self.heard(kind)}


class Storage:
    """Supabase's storage: what was kept. ``refuses`` the next so many times."""

    def __init__(self) -> None:
        self.kept: dict[str, bytes] = {}
        self.refuses = 0
        self.tries = 0

    async def upload(self, *, bucket: str, path: str, content: bytes, **_: Any) -> None:
        self.tries += 1
        if self.refuses:
            self.refuses -= 1
            raise RuntimeError("Payment required")
        self.kept[f"{bucket}/{path}"] = content

    async def create_signed_url(self, *, bucket: str, path: str, **_: Any) -> str:
        return f"https://storage.test/{bucket}/{path}"

    async def remove(self, *, bucket: str, path: str) -> None:
        self.kept.pop(f"{bucket}/{path}", None)


class Messages:
    """Brevo and Semaphore: every email, and every code by SMS. ``answers`` is not set
    while they take their time."""

    def __init__(self) -> None:
        self.emails: list[dict[str, Any]] = []
        self.codes: list[tuple[str, str]] = []
        self.answers = asyncio.Event()
        self.answers.set()

    async def send(self, **email: Any) -> None:
        self.emails.append(email)
        await self.answers.wait()

    async def send_otp(self, *, number: str, code: str, message: str) -> SentMessage:
        self.codes.append((number, code))
        await self.answers.wait()
        return SentMessage(message_id=str(len(self.codes)), status="Pending", network="Globe")

    def link(self, to: str) -> str:
        """The link in the newest email to this address, without the server's name."""
        text = next(e["text"] for e in reversed(self.emails) if e["to"] == to)
        return "/" + next(w for w in text.split() if "?token=" in w).split("/", 3)[3]


class SignIns:
    """Supabase's part of signing in. Everybody's password is ``PASSWORD`` until it is
    changed, and as there, every sign-in is a session of its own."""

    PASSWORD = "right-password"

    def __init__(self, db: asyncpg.Connection) -> None:
        self.db = db

    async def _set_password(self, who: UUID, password: str) -> None:
        await self.db.execute(
            "update auth.users set encrypted_password = $2 where id = $1", who, password
        )

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        path, params = request.url.path.removeprefix("/auth/v1"), request.url.params
        body = json.loads(request.content or b"{}")
        if path == "/admin/users":
            try:
                made = await self.db.fetchval(
                    "insert into auth.users (email, encrypted_password) values ($1, $2) "
                    "returning id",
                    body["email"], body["password"],
                )
            except asyncpg.UniqueViolationError:
                return httpx.Response(422, json={"msg": "User already registered"})
            return httpx.Response(200, json={"id": str(made)})
        if request.method == "PUT" and path.startswith("/admin/users/"):
            who = UUID(path.rsplit("/", 1)[1])
            if "password" in body:
                await self._set_password(who, body["password"])
            if "ban_duration" in body:
                await self.db.execute(
                    "update auth.users set banned_until = case when $2 then null "
                    "else now() + interval '100 years' end where id = $1",
                    who, body["ban_duration"] == "none",
                )
            return httpx.Response(200, json={})
        if path == "/admin/generate_link":
            who = await self.db.fetchval(
                "select id from auth.users where email = $1", body["email"]
            )
            link = f"{body['redirect_to']}#access_token={token(who, uuid4())}"
            return httpx.Response(200, json={"action_link": link})
        if request.method == "PUT" and path == "/user":
            who = UUID(
                jwt.decode(
                    request.headers["authorization"][7:], SECRET, algorithms=["HS256"],
                    audience="authenticated",
                )["sub"]
            )
            await self._set_password(who, body["password"])
            return httpx.Response(200, json={"id": str(who)})
        if path == "/token" and params["grant_type"] == "password":
            row = await self.db.fetchrow(
                "select id, encrypted_password, banned_until > now() as banned "
                "from auth.users where email = $1",
                body["email"],
            )
            if row is None or body["password"] != (row["encrypted_password"] or self.PASSWORD):
                return httpx.Response(400, json={"msg": "Invalid login credentials"})
            if row["banned"]:
                return httpx.Response(400, json={"msg": "User is banned"})
            who = row["id"]
            session = uuid4()
            await self.db.execute(
                "insert into auth.sessions (id, user_id, created_at) "
                "values ($1, $2, clock_timestamp())",
                session, who,
            )
            return httpx.Response(200, json={
                "access_token": token(who, session), "refresh_token": str(session),
                "user": {"id": str(who), "email": body["email"]},
            })
        if path == "/logout":
            claims = jwt.decode(
                request.headers["authorization"][7:], SECRET, algorithms=["HS256"],
                audience="authenticated",
            )
            await self.db.execute(
                "delete from auth.sessions where user_id = $1 and case $3 "
                "when 'local' then id = $2 when 'others' then id <> $2 else true end",
                UUID(claims["sub"]), UUID(claims["session_id"]), params.get("scope", "global"),
            )
            return httpx.Response(204)
        return httpx.Response(503, json={"message": f"{request.url.host} is not here"})


def token(user_id: UUID, session: object = None) -> str:
    now = int(time.time())
    claims = {
        "sub": str(user_id), "aud": "authenticated", "role": "authenticated",
        "iat": now, "exp": now + 3000,
    }
    if session:
        claims["session_id"] = str(session)
    return jwt.encode(claims, SECRET, algorithm="HS256")


class Line:
    """An app's live line."""

    def __init__(self, sign_in: dict[str, str]) -> None:
        self.heard: list[dict[str, Any]] = []
        self.closed = False
        self._to_server: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self._to_server.put_nowait({"type": "websocket.connect"})
        scope = {
            "type": "websocket", "asgi": {"version": "3.0"}, "scheme": "ws", "path": "/ws",
            "raw_path": b"/ws", "root_path": "", "query_string": b"", "client": None,
            "server": None, "subprotocols": [],
            "headers": [(k.lower().encode(), v.encode()) for k, v in sign_in.items()],
        }
        self._running = asyncio.create_task(app(scope, self._to_server.get, self._from_server))

    async def _from_server(self, message: dict[str, Any]) -> None:
        if message["type"] == "websocket.close":
            self.closed = True
            self._to_server.put_nowait({"type": "websocket.disconnect", "code": message["code"]})
        elif message["type"] == "websocket.send":
            self.heard.append(json.loads(message["text"]))

    async def say(self, **message: Any) -> None:
        self._to_server.put_nowait({"type": "websocket.receive", "text": json.dumps(message)})
        await self.settled()

    async def settled(self) -> None:
        """What was said is answered, or the line is over."""
        for _ in range(200):
            await asyncio.sleep(0.005)
            if self._running.done() or (self._to_server.empty() and self.heard):
                break

    def news(self) -> list[str]:
        """The fires it told of, each once."""
        return list(dict.fromkeys(m["area"]["id"] for m in self.heard if m["type"] == "area"))

    async def end(self) -> None:
        if not self._running.done():
            self._to_server.put_nowait({"type": "websocket.disconnect", "code": 1000})
        await asyncio.wait_for(self._running, 5)


# --------------------------------------------------------------------------- #
# What a test does with them
# --------------------------------------------------------------------------- #
@dataclass
class World:
    db: asyncpg.Connection
    client: httpx.AsyncClient
    phones: Phones = field(default_factory=Phones)
    storage: Storage = field(default_factory=Storage)
    messages: Messages = field(default_factory=Messages)
    lines: list[Line] = field(default_factory=list)

    def signed_in(self, name: str) -> dict[str, str]:
        return {"Authorization": "Bearer " + token(uid(name))}

    async def sign_in(self, name: str, password: str = SignIns.PASSWORD) -> dict[str, str]:
        """With the password, on one more phone."""
        answer = await self.client.post(
            "/auth/login", json={"email": f"{name}@example.com", "password": password}
        )
        assert answer.is_success, answer.text
        return {"Authorization": "Bearer " + answer.json()["access_token"]}

    async def line(self, name: str, sign_in: dict[str, str] | None = None) -> Line:
        """Its live line, following the map."""
        line = Line(sign_in or self.signed_in(name))
        self.lines.append(line)
        await line.say(action="subscribe", channel="map:areas")
        return line

    async def get(self, who: str, path: str) -> httpx.Response:
        return await self.client.get(path, headers=self.signed_in(who))

    async def post(self, who: str, path: str, **body: Any) -> httpx.Response:
        return await self.client.post(path, headers=self.signed_in(who), json=body)

    async def report(
        self, who: str, at: tuple[float, float] = HERE, **extra: Any
    ) -> httpx.Response:
        return await self.client.post(
            "/reports/submit",
            headers=self.signed_in(who),
            data={"device_lat": repr(at[0]), "device_lng": repr(at[1]), **extra},
            files={"photo": ("fire.jpg", photo(), "image/jpeg")},
        )

    async def fire(self, who: str = "citizen1", at: tuple[float, float] = HERE) -> str:
        """A new fire; its id."""
        answer = await self.report(who, at)
        assert answer.status_code == 201, answer.text
        await self.quiet()
        return str(answer.json()["area_id"])

    async def going(self, who: str, fire: str, **body: Any) -> httpx.Response:
        return await self.post(who, f"/incidents/{fire}/self-dispatch", **body)

    async def refuse(self, table: str, times: int | None = None) -> None:
        """The database refuses to write to this table: so many times, or always."""
        await self.db.execute(
            f"""
            create sequence if not exists public.refused_{table};
            create or replace function public.refuse_{table}() returns trigger language plpgsql
            as $$ begin
              if nextval('public.refused_{table}') <= {times if times is not None else 10**9} then
                raise exception 'made to fail' using errcode = 'query_canceled';
              end if;
              return new;
            end $$;
            create or replace trigger refuse_it before insert or update on public.{table}
              for each row execute function public.refuse_{table}();
            """
        )

    async def quiet(self) -> None:
        """Whatever was set off is done."""
        await finish_reports()
        while fire_broadcast._running:
            await asyncio.wait(set(fire_broadcast._running), timeout=10)

    async def citizen(self, name: str, **more: Any) -> UUID:
        """One more citizen."""
        return await add_person(self.db, name, **more)

    async def status(self, fire: str) -> str:
        return str(await self.db.fetchval(
            "select status::text from public.areas where id = $1", UUID(fire)
        ))

    async def fires(self) -> list[str]:
        """Every fire's status, oldest first."""
        return [r[0] for r in await self.db.fetch(
            "select status::text from public.areas order by created_at, version"
        )]

    async def later(self, fire: str, minutes: float) -> None:
        """As if this fire had been quiet for so long."""
        area = UUID(fire)
        async with self.db.transaction():
            # Past the triggers, which stamp updated_at.
            await self.db.execute("set local session_replication_role = replica")
            for query in (
                "update public.areas set created_at = created_at - $2::interval, "
                "updated_at = updated_at - $2::interval, reported_at = reported_at - $2::interval, "
                "verified_at = verified_at - $2::interval where id = $1",
                "update public.reports set created_at = created_at - $2::interval where id in "
                "(select report_id from public.area_reports where area_id = $1)",
                "update public.area_alerts set alerted_at = alerted_at - $2::interval, "
                "tried_at = tried_at - $2::interval where area_id = $1",
                "update public.dispatch_logs set dispatched_at = dispatched_at - $2::interval "
                "where area_id = $1",
            ):
                await self.db.execute(query, area, _minutes(minutes))


def _minutes(n: float) -> Any:
    from datetime import timedelta

    return timedelta(minutes=n)


def ok(answers: Iterable[httpx.Response]) -> list[int]:
    return sorted(a.status_code for a in answers)
