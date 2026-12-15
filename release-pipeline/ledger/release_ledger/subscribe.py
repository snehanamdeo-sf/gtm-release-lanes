"""Change-event subscriber: Salesforce Pub/Sub API -> ledger record_changes.jsonl.

    live:    python -m release_ledger.subscribe --org gtm-release-lanes --data live_data
    replay:  python -m release_ledger.subscribe --data DIR --replay events.jsonl --schema schema.json

    Salesforce ──gRPC Subscribe──▶ Avro payload ──decode──▶ event dict
                                                               │ cdc.to_rows
                                                               ▼
                          DIR/record_changes.jsonl ◀── one row per record x field
                          DIR/replay_id            ◀── resume point after a restart

Live mode needs: pip install -e '.[live]' and a logged-in sf CLI org.
Replay mode needs nothing: it runs the same cdc.to_rows on recorded events.
"""

import argparse
import io
import json
import queue
import subprocess
import sys
import time
from pathlib import Path

from . import cdc
from .record_deploy import init_data_dir

ENDPOINT = "api.pubsub.salesforce.com:7443"
PROTO_DIR = Path(__file__).resolve().parent / "proto"


class LedgerWriter:
    """Appends rows; reads deploys.json each time so new releases count at once."""

    def __init__(self, data_dir):
        self.dir = init_data_dir(data_dir)
        self.count = 0

    def write(self, event, schema):
        deploys = json.loads((self.dir / "deploys.json").read_text())
        t = cdc.iso_ms(event["ChangeEventHeader"]["commitTimestamp"])
        try:
            rows = cdc.to_rows(event, schema, cdc.write_fields_at(deploys, t))
        except cdc.GapEvent as gap:
            print(f"  gap: {gap}", file=sys.stderr)
            return []
        with open(self.dir / "record_changes.jsonl", "a") as f:
            for r in rows:
                f.write(json.dumps(r) + "\n")
        self.count += len(rows)
        return rows


def show(rows):
    for r in rows:
        print(f"  {r['changed_at']}  {r['object']} {r['record_id']}  {r['field']} -> "
              f"{r['new_value']}  ({r['origin']}, {r['changed_by']})")


def replay(data_dir, events_path, schema_path):
    writer = LedgerWriter(data_dir)
    schema = Path(schema_path).read_text()
    with open(events_path) as f:
        for line in f:
            if line.strip():
                show(writer.write(json.loads(line), schema))
    return writer.count


# ---- live ---------------------------------------------------------------------

def org_auth(alias):
    """Access token, instance URL and org id from the sf CLI's stored login."""
    out = subprocess.run(["sf", "org", "display", "--target-org", alias, "--json"],
                         check=True, capture_output=True, text=True).stdout
    r = json.loads(out)["result"]
    return (("accesstoken", r["accessToken"]), ("instanceurl", r["instanceUrl"]),
            ("tenantid", r["id"]))


def _stubs():
    gen = PROTO_DIR / "_gen"
    if not (gen / "pubsub_api_pb2_grpc.py").exists():
        from grpc_tools import protoc
        gen.mkdir(exist_ok=True)
        rc = protoc.main(["protoc", f"-I{PROTO_DIR}", f"--python_out={gen}",
                          f"--grpc_python_out={gen}", str(PROTO_DIR / "pubsub_api.proto")])
        if rc != 0:
            raise RuntimeError("protoc failed")
    sys.path.insert(0, str(gen))
    import pubsub_api_pb2 as pb2
    import pubsub_api_pb2_grpc as pb2_grpc
    return pb2, pb2_grpc


def live(org, data_dir, topic, batch=100, max_seconds=None):
    import certifi
    import fastavro
    import grpc

    pb2, pb2_grpc = _stubs()
    writer = LedgerWriter(data_dir)
    replay_file = writer.dir / "replay_id"
    with open(certifi.where(), "rb") as f:
        creds = grpc.ssl_channel_credentials(f.read())
    stub = pb2_grpc.PubSubStub(grpc.secure_channel(ENDPOINT, creds))
    auth = org_auth(org)

    def fetch():
        if replay_file.exists():   # resume where we stopped (change events are kept 3 days)
            return pb2.FetchRequest(topic_name=topic, replay_preset=pb2.ReplayPreset.CUSTOM,
                                    replay_id=bytes.fromhex(replay_file.read_text().strip()),
                                    num_requested=batch)
        return pb2.FetchRequest(topic_name=topic, replay_preset=pb2.ReplayPreset.LATEST,
                                num_requested=batch)

    requests = queue.Queue()
    requests.put(fetch())

    def request_stream():
        while True:
            yield requests.get()

    schemas = {}
    started = time.time()
    print(f"subscribed to {topic} on {org}; writing to {writer.dir}", flush=True)
    for resp in stub.Subscribe(request_stream(), metadata=auth):
        for ce in resp.events:
            sid = ce.event.schema_id
            if sid not in schemas:
                js = stub.GetSchema(pb2.SchemaRequest(schema_id=sid), metadata=auth).schema_json
                schemas[sid] = (js, fastavro.parse_schema(json.loads(js)))
            js, parsed = schemas[sid]
            event = fastavro.schemaless_reader(io.BytesIO(ce.event.payload), parsed)
            show(writer.write(event, js))
            sys.stdout.flush()
        if resp.latest_replay_id:
            replay_file.write_text(resp.latest_replay_id.hex())
        if resp.pending_num_requested == 0:
            requests.put(pb2.FetchRequest(topic_name=topic, num_requested=batch))
        if max_seconds and time.time() - started > max_seconds:
            break
    return writer.count


def main(argv=None):
    p = argparse.ArgumentParser(prog="release_ledger.subscribe", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--data", required=True, help="ledger data folder to append to")
    p.add_argument("--org", default="gtm-release-lanes", help="sf CLI org alias (live mode)")
    p.add_argument("--topic", default="/data/QuoteChangeEvent")
    p.add_argument("--max-seconds", type=float, help="stop after this long (live mode)")
    p.add_argument("--replay", help="JSONL of decoded change events (offline mode)")
    p.add_argument("--schema", help="Avro schema JSON for --replay")
    a = p.parse_args(argv)
    if a.replay:
        if not a.schema:
            p.error("--replay needs --schema")
        n = replay(a.data, a.replay, a.schema)
    else:
        n = live(a.org, a.data, a.topic, max_seconds=a.max_seconds)
    print(f"{n} field changes written to {a.data}/record_changes.jsonl")


if __name__ == "__main__":
    main()
