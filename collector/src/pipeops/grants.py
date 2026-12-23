"""Who may read which tables, by the rights that the warehouse has given. It only asks, and changes none.

`fetch` saves them. What Postgres says comes from its own functions, so roles inside roles count, and so does
what everyone was given. BigQuery has rights on the project, a dataset and a table, and nowhere says who is in
a group.
"""

import json
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from . import warehouse
from .audience import level
from .config import Config
from .graph import SENSITIVITY, ConfigError, Graph, table_address
from .reads import SHARD
from .values import personal_columns

EVERYONE = "everyone"
READING = {
    "READER", "WRITER", "OWNER", "roles/reader", "roles/writer", "roles/admin",
    *(f"roles/bigquery.{r}" for r in ("dataViewer", "dataEditor", "dataOwner", "admin", "studioAdmin")),
}  # fmt: skip
# A basic role on the project reads only the datasets that name it.
BASIC = {"roles/viewer": "projectReaders", "roles/editor": "projectWriters", "roles/owner": "projectOwners"}
ANYONE = {"allUsers", "allAuthenticatedUsers"}
# Whoever may become another role has its rights too, even where they have to ask for them.
POSTGRES = """
with logins as (
  select oid, rolname, rolsuper from pg_catalog.pg_roles
  where rolcanlogin and has_database_privilege(oid, current_database(), 'CONNECT')
), may_be as (
  select l.oid as login, r.oid as role, r.rolname, r.rolsuper or r.rolname = 'pg_read_all_data' as everything,
    r.rolsuper or r.rolbypassrls as every_row
  from logins l join pg_catalog.pg_roles r
    on r.oid = l.oid or (not l.rolsuper and pg_has_role(l.oid, r.oid, '{member}'))
), accounts as (
  select l.oid, l.rolname, bool_or(m.everything) as everything,
    array_agg(m.rolname::text order by m.rolname) filter (where m.role != l.oid) as roles
  from logins l join may_be m on m.login = l.oid group by 1, 2
)"""
ACCOUNTS = "select rolname, everything, roles from accounts order by 1"
RIGHTS = """, tables as (
  select c.*, n.nspname from pg_catalog.pg_class c join pg_catalog.pg_namespace n on n.oid = c.relnamespace
  where c.relkind in ('r', 'v', 'm', 'f', 'p') and n.nspname !~ '^pg_' and n.nspname != 'information_schema'
), given as (
  select t.oid, a.grantee from tables t, aclexplode(coalesce(t.relacl, acldefault('r', t.relowner))) a
  where a.privilege_type = 'SELECT'
  union select t.oid, a.grantee from tables t join pg_catalog.pg_attribute c on c.attrelid = t.oid,
    aclexplode(c.attacl) a where a.privilege_type = 'SELECT'
), rights as (
  select a.oid as login, a.rolname, t.oid, t.nspname, t.relname, t.relowner, t.relrowsecurity,
    t.relforcerowsecurity, bool_or(has_table_privilege(m.role, t.oid, 'SELECT')) as whole
  from accounts a join may_be m on m.login = a.oid
  join tables t on has_schema_privilege(m.role, t.relnamespace, 'USAGE')
    and has_any_column_privilege(m.role, t.oid, 'SELECT')
  where not a.everything group by 1, 2, 3, 4, 5, 6, 7, 8
)
select rolname, nspname, relname,
  case when not whole then array(
    select lower(c.attname) from pg_catalog.pg_attribute c
    where c.attrelid = r.oid and c.attnum > 0 and not c.attisdropped and exists (
      select from may_be m
      where m.login = r.login and has_column_privilege(m.role, r.oid, c.attnum, 'SELECT'))
    order by 1) end,
  array(
    select case when g.grantee = 0 then '{everyone}' else m.rolname::text end
    from given g left join may_be m on m.login = r.login and m.role = g.grantee
    where g.oid = r.oid and g.grantee != r.login and (g.grantee = 0 or m.role is not null) order by 1),
  relrowsecurity and not exists (
    select from may_be m where m.login = r.login
      and (m.every_row or (m.role = r.relowner and not r.relforcerowsecurity)))
from rights r order by 1, 2, 3"""


def fetch(url: str, policy: Path | None = None) -> dict[str, Any]:
    if url.startswith("bigquery://"):
        return _bigquery(url, json.loads(policy.read_text()) if policy else None)
    if policy:
        raise ConfigError("--policy is what gcloud says of a BigQuery project")
    with warehouse.connect(url) as ask:
        [(database, version)] = ask("select current_database(), current_setting('server_version_num')::int")
        base = POSTGRES.format(member="SET" if version >= 160000 else "MEMBER")
        accounts = [
            _with(who=who, everything=everything, roles=roles or [])
            for who, everything, roles in ask(f"{base} {ACCOUNTS}")
        ]
        rights = [
            _with(who=who, table=table_address(database, schema, table), columns=columns, by=by,
                  some_rows=some_rows)
            for who, schema, table, columns, by, some_rows in ask(base + RIGHTS.format(everyone=EVERYONE))
        ]  # fmt: skip
    return {
        "asked_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "accounts": accounts,
        "rights": rights,
    }


def _with(**fields: Any) -> dict[str, Any]:
    """An empty list of columns says something: whoever has none of them reads nothing."""
    return {k: v for k, v in fields.items() if v or (k == "columns" and v is not None)}


def columns_for(access: dict[str, Any], who: str) -> dict[str, list[str] | None] | None:
    """What one account may read: the columns by table, None for all of them. None when nobody knows."""
    rights = access.get("rights")
    if not rights or rights.get("lacks") or who in rights["everything"]:
        return None
    return {at: g.get("columns") for g in rights["given"] if g["who"] == who for at in g["tables"]}


def _bigquery(url: str, policy: dict[str, Any] | None) -> dict[str, Any]:
    whole: dict[str, list[str]] = {}
    for bound in (policy or {}).get("bindings", []):  # A role comes twice when one of them has a condition.
        whole.setdefault(bound["role"], []).extend(bound.get("members", []))
    basic = {name: whole.get(role, []) for role, name in BASIC.items()}
    wide = [(m, "rights on the project") for role, ms in whole.items() if role in READING for m in ms]
    rights: dict[tuple[str, str], dict[str, Any]] = {}
    lacks = ["rights on a folder or the organisation", "who is in a group", "rows that a policy hides"]
    lacks += [] if policy else ["rights on the project (--policy)"]
    with warehouse.bigquery_client(url) as client:
        single = True
        for listed in client.list_datasets():
            given = list(wide)
            for entry in client.get_dataset(listed.reference).access_entries:
                if entry.role in READING:  # A view that may read it has none.
                    members = basic.get(entry.entity_id) or [_member(entry.entity_type, entry.entity_id)]
                    given += [(m, "rights on the dataset") for m in members]
            for item in client.list_tables(listed.reference):
                own = []
                if single:
                    try:
                        own = _of_table(client, item.reference)
                    except warehouse.CannotAsk:  # That needs more than reading the dataset does.
                        single = False
                tagged = [f.name.lower() for f in client.get_table(item.reference).schema if f.policy_tags]
                at = table_address(item.project, item.dataset_id, item.table_id)
                for member, how in [*given, *own]:
                    right = rights.setdefault((member, at), {"by": set(), **_with(unsure=tagged)})
                    right["by"] |= {how} - {""}
    members = sorted({m for m, _ in rights if not m.startswith("deleted:")})
    return {
        "asked_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "lacks": lacks + ([] if single else ["rights on single tables"]),
        "accounts": [
            _with(who=_name(m), group=not m.startswith(("user:", "serviceAccount:"))) for m in members
        ],
        "rights": [
            _with(who=_name(m), table=at, **{**right, "by": sorted(right["by"])})
            for (m, at), right in sorted(rights.items())
        ],
    }  # fmt: skip


def _of_table(client: Any, table: Any) -> list[tuple[str, str]]:
    from google.cloud.bigquery import DEFAULT_RETRY

    with warehouse.refusals():
        found = client.get_iam_policy(table, retry=DEFAULT_RETRY.with_timeout(10))
    return [(m, "") for b in found.bindings if b["role"] in READING for m in b["members"]]


def _member(kind: str, who: str) -> str:
    """A dataset names people in other words than a policy does."""
    said = {"userByEmail": "user:", "groupByEmail": "group:", "domain": "domain:"}
    return said.get(kind, "") + who


def _name(member: str) -> str:
    if member in ANYONE:
        return EVERYONE
    if member in BASIC.values():
        return f"{member.removeprefix('project').lower()} of the project"
    return member.rpartition(":")[2].lower()


def add(graph: Graph, file: Path | None, config: Config) -> None:
    """Put the rights into what is known about access, and next to them where they go further than a label."""
    personal: dict[str, list[str]] = {}
    for at, name in sorted(personal_columns(graph)):
        if graph.nodes[at]["stage"] != "output":
            personal.setdefault(at, []).append(name)
    graph.access["personal"] = personal
    if not file:
        return
    saved = json.loads(file.read_text())
    accounts = {a["who"]: a for a in saved["accounts"] if a["who"] not in config.accounts}
    cleared = {who: _cleared(a, config) for who, a in accounts.items()}
    same: dict[str, dict[str, Any]] = {}
    above = set()
    for right in saved["rights"]:
        who, at = right["who"], right.pop("table")
        at = at if at in graph.nodes else SHARD.sub("_*", at)
        if who not in accounts or at not in graph.nodes:
            continue
        entry = same.setdefault(json.dumps(right, sort_keys=True), {**right, "tables": []})
        if at not in entry["tables"]:
            entry["tables"].append(at)
        limit = cleared[who] or ("internal" if who == EVERYONE or EVERYONE in right.get("by", []) else None)
        node = graph.nodes[at]
        if limit and SENSITIVITY[level(node)] > SENSITIVITY[limit] and _strict(node, right.get("columns")):
            above.add((at, who))
    graph.access["rights"] = {
        "asked_at": saved["asked_at"],
        **{k: saved[k] for k in ("lacks",) if saved.get(k)},
        "everything": sorted(who for who, a in accounts.items() if a.get("everything")),
        "groups": sorted(who for who, a in accounts.items() if a.get("group")),
        "given": list(same.values()),
        "above": sorted(map(list, above)),
    }


def given(graph: Graph, accounts: dict[str, str]) -> list[dict[str, Any]]:
    """Every report, file and reader that personal data got to, or can, and who gets it after that.

    Of people it is what they read. `accounts` are those of declared consumers, who get no more than they may.
    """
    personal, parents = personal_columns(graph), graph.parents()
    onward: dict[str, list[str]] = {}
    for source, target in graph.edges:
        onward.setdefault(source, []).append(target)
    out = []
    for at, node in graph.nodes.items():
        if node["stage"] != "output":
            continue
        if node.get("kind") == "account":
            its = [r for r in graph.access["reads"] if r.get("node") == at]
            found = {(r["table"], name) for r in its for name in r.get("personal", [])}
        else:
            found = {(p, c["name"]) for p in parents[at] for c in graph.nodes[p]["columns"]} & personal
            if at in accounts and (allowed := columns_for(graph.access, accounts[at])) is not None:
                found = {(t, c) for t, c in found if t in allowed and (allowed[t] is None or c in allowed[t])}
        if found:
            out.append({"node": at, "personal": sorted(map(list, found)), "to": sorted(onward.get(at, []))})
    return out


def _cleared(account: dict[str, Any], config: Config) -> str | None:
    """How strict a label they may see, by name, then by the domain of their address or their roles."""
    who = account["who"].lower()
    known = {str(k).lower(): v for k, v in {**config.readers.get("who", {}), **config.cleared}.items()}
    if who in known:
        return known[who]
    wider = [f"@{who.rpartition('@')[2]}"] if "@" in who else []
    levels = [known[name] for name in [*wider, *map(str.lower, account.get("roles", []))] if name in known]
    return max(levels, key=SENSITIVITY.__getitem__, default=None)


def _strict(node: dict[str, Any], columns: Iterable[str] | None) -> bool:
    """Where somebody marked the personal columns, those are why the table is strict."""
    marked = {c["name"] for c in node["columns"] if c.get("pii")}
    return columns is None or not marked or not marked.isdisjoint(columns)
