"""Turn a decoded Salesforce change event into ledger rows. Pure functions, no network.

One change event = one transaction on one object. It carries:

    ChangeEventHeader.changeType     CREATE | UPDATE | DELETE | UNDELETE | GAP_*
    ChangeEventHeader.changedFields  bitmap: which fields changed (UPDATE only)
    ChangeEventHeader.recordIds      the records (several if the same change hit many)
    ChangeEventHeader.commitUser     whose save it was (also when a trigger did the write)
    <Field>                          NEW value of each changed field. Never the old one.

    decoded event --decode_bitmap--> field names --to_rows--> record_changes rows
                                                   (one per record x field)

Pub/Sub API sends changedFields as hex bitmaps over the Avro schema's field
order: bit i set means schema.fields[i] changed. '3-0x02' means nested field 1
of the compound field at position 3 (e.g. an address). See
https://developer.salesforce.com/docs/platform/pub-sub-api/guide/event-deserialization-considerations.html
"""

import json
from datetime import datetime, timezone

SYSTEM_FIELDS = {"ChangeEventHeader", "Id", "CreatedDate", "CreatedById",
                 "LastModifiedDate", "LastModifiedById", "SystemModstamp", "LastReferencedDate",
                 "LastViewedDate"}


# ---- schema and bitmaps ---------------------------------------------------------

def _record_type(t):
    """The record schema inside an Avro type, or None. Unions are ["null", {...}]."""
    if isinstance(t, list):
        for s in t:
            r = _record_type(s)
            if r:
                return r
    elif isinstance(t, dict) and t.get("type") == "record":
        return t
    return None


def schema_fields(schema):
    """[(name, [nested names] or None)] in schema order. Takes a dict or JSON text."""
    if isinstance(schema, str):
        schema = json.loads(schema)
    out = []
    for f in schema["fields"]:
        nested = _record_type(f["type"])
        out.append((f["name"], [n["name"] for n in nested["fields"]] if nested and
                    f["name"] != "ChangeEventHeader" else None))
    return out


def _bits(hexstr):
    n = int(hexstr, 16)
    i = 0
    while n:
        if n & 1:
            yield i
        n >>= 1
        i += 1


def decode_bitmap(bitmaps, fields):
    """['0x1A', '3-0x02'] -> field names, nested ones as 'Parent.Child'."""
    names = []
    for b in bitmaps or []:
        if b.startswith("0x"):
            names += [fields[i][0] for i in _bits(b)]
        else:
            pos, nested_hex = b.split("-", 1)
            parent, children = fields[int(pos)]
            names += [f"{parent}.{children[i]}" for i in _bits(nested_hex)]
    return names


def encode_bitmap(names, fields):
    """Inverse of decode_bitmap, top-level fields only. Used to build test fixtures."""
    index = {name: i for i, (name, _) in enumerate(fields)}
    return [hex(sum(1 << index[n] for n in names))]


# ---- values -------------------------------------------------------------------

def norm(v):
    """One text form for values from change events and from SOQL snapshots."""
    if v is None:
        return None
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def iso_ms(ms):
    return datetime.fromtimestamp(ms / 1000, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _get(event, name):
    if "." in name:
        parent, child = name.split(".", 1)
        return (event.get(parent) or {}).get(child)
    return event.get(name)


# Client ids that mean "a person at a keyboard": Salesforce's own UI, and the sf
# CLI, which stands in for reps in the live demo.
HUMAN_CLIENTS = ("SfdcInternalAPI", "sfdx toolbelt")


def _client(change_origin):
    """'com/salesforce/api/rest/66.0;client=foo' -> 'foo', or None."""
    for part in (change_origin or "").split(";"):
        if part.startswith("client="):
            return part[len("client="):]
    return None


# ---- origin -------------------------------------------------------------------

def origin(field, changed, write_fields, change_origin):
    """user | automation | integration, for one field of one event.

    Change events don't say which automation wrote a field: a trigger's write
    lands in the same event as the user's edit, under the user's name. So:

      ride-along rule: a field some deployed release can write, that changed
      together with fields no release writes, was written by automation.
      ("Rep changed Status; Discount__c moved with it.")

    Then a client id in changeOrigin marks an integration, unless it is one of
    HUMAN_CLIENTS. Anything else is a user.
    Known misses: a user editing only a written field (e.g. typing a discount
    the trigger then caps) reads as a user edit, so it is never blamed.
    """
    others = [c for c in changed if c not in write_fields]
    if field in write_fields and others:
        return "automation"
    client = _client(change_origin)
    if client and not client.startswith(HUMAN_CLIENTS):
        return "integration"
    return "user"


# ---- rows -----------------------------------------------------------------------

def to_rows(event, schema, write_fields=()):
    """Ledger record_changes rows for one decoded change event.

    write_fields: {'Quote.Discount__c', ...}, fields any release deployed
    before this event can write. Returns [] for DELETE/UNDELETE, and raises
    GapEvent for GAP_* events (they carry no field values).
    """
    h = event["ChangeEventHeader"]
    ctype, obj = h["changeType"], h["entityName"]
    if ctype.startswith("GAP_"):
        raise GapEvent(f"{ctype} on {obj} {h['recordIds']}: values not delivered, "
                       "take a snapshot to recover them")
    fields = schema_fields(schema)
    if ctype == "UPDATE":
        changed = decode_bitmap(h.get("changedFields"), fields)
        changed += [n for n in decode_bitmap(h.get("nulledFields"), fields) if n not in changed]
    elif ctype == "CREATE":
        changed = [name for name, _ in fields if event.get(name) is not None]
    else:
        return []
    changed = [c for c in changed if c.split(".")[0] not in SYSTEM_FIELDS]
    qualified = {f"{obj}.{c}" for c in changed}
    wf = set(write_fields) if ctype == "UPDATE" else set()  # a create has no "before" to protect

    rows = []
    for rid in h["recordIds"]:
        for c in changed:
            rows.append({
                "event_id": f"{h['transactionKey']}/{h['sequenceNumber']}/{rid}/{c}",
                "object": obj, "record_id": rid, "field": c,
                "new_value": norm(_get(event, c)),
                "changed_at": iso_ms(h["commitTimestamp"]),
                "origin": origin(f"{obj}.{c}", qualified, wf, h.get("changeOrigin")),
                "changed_by": h["commitUser"],
            })
    return rows


class GapEvent(Exception):
    pass


def write_fields_at(deploys, changed_at):
    """Fields any release deployed at or before this time can write."""
    return {w for d in deploys if d["deployed_at"] <= changed_at for w in d["writes"]}
