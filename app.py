"""D2C Lab store API: real HTTP version of the lab console. Same data, same keys."""
import csv, gzip, io, json, os, datetime as dt
from pathlib import Path
from starlette.applications import Starlette
from starlette.responses import JSONResponse, Response, FileResponse, HTMLResponse, StreamingResponse
from starlette.routing import Route

D = Path(__file__).parent / "data"
BRANDS = {"a": "Kosha Naturals", "b": "Tiffin Tales", "c": "Stride Lab"}
KEYS = {"sk_live_A_k7Q2mX9fR4": "a", "sk_live_B_p3Lw8Zt6Hn": "b", "sk_live_C_v9Ys2Dq5Jb": "c"}
DATA = {s: json.load(open(D / f"{s}.json")) for s in "abc"}
GROUPS = ["sku", "category", "month", "utm_source", "status", "payment_mode"]
FILES = {"google-ads-export.xlsx", "meta-ads-export.xlsx", "finance-pack.xlsx"}

def err(code, kind, msg):
    return JSONResponse({"error": kind, "message": msg}, status_code=code)

def auth(request, s):
    if s not in BRANDS:
        return err(404, "not_found", "Unknown brand. Use a, b or c.")
    h = request.headers.get("authorization", "")
    if not h:
        return err(401, "unauthorized", "Missing API key. Send header: Authorization: Bearer <key>")
    if not h.lower().startswith("bearer "):
        return err(401, "unauthorized", "Authorization header must look like: Bearer <key>")
    owner = KEYS.get(h[7:].strip())
    if not owner:
        return err(401, "unauthorized", "Invalid API key")
    if owner != s:
        return err(403, "forbidden", f"This key does not have access to brand: {BRANDS[s]}")
    return None

def as_csv(rows):
    if not rows:
        return ""
    cols = list(dict.fromkeys(k for r in rows for k in r))
    b = io.StringIO(); w = csv.DictWriter(b, cols); w.writeheader(); w.writerows(rows)
    return b.getvalue()

def out(request, body, rows=None):
    if request.query_params.get("format") == "csv":
        return Response(as_csv(rows if rows is not None else (body if isinstance(body, list) else [])), media_type="text/csv")
    return JSONResponse(body)

def day(v, dflt):
    v = v or dflt
    try:
        x = dt.date.fromisoformat(v); assert dt.date(2026, 1, 1) <= x <= dt.date(2026, 11, 30); return x
    except Exception:
        raise ValueError(f"Bad date '{v}'. Use YYYY-MM-DD between 2026-01-01 and 2026-11-30.")

def order_rows(s, lo, hi):
    for m in range(lo.month, hi.month + 1):
        with gzip.open(D / f"{s}-orders-2026-{m:02d}.csv.gz", "rt", newline="") as f:
            r = csv.reader(f); head = next(r)
            for row in r:
                if lo.isoformat() <= row[1] <= hi.isoformat():
                    yield head, row

def orders(s, q):
    lo, hi = day(q.get("from"), "2026-01-01"), day(q.get("to"), "2026-11-30")
    if lo > hi:
        raise ValueError("from is after to.")
    if q.get("format") == "csv":
        def gen():
            first = True
            for head, row in order_rows(s, lo, hi):
                if first:
                    yield ",".join(head) + "\n"; first = False
                yield ",".join(row) + "\n"
        name = f"{BRANDS[s].replace(' ', '-')}-orders-{lo}-to-{hi}.csv"
        return StreamingResponse(gen(), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{name}"'})
    try:
        limit = int(q.get("limit", 500)); offset = int(q.get("offset", 0)); assert 1 <= limit <= 5000 and offset >= 0
    except Exception:
        raise ValueError("limit must be 1 to 5000 and offset 0 or more.")
    rows, total = [], 0
    for head, row in order_rows(s, lo, hi):
        if offset <= total < offset + limit:
            rows.append({k: (int(v) if k in ("qty", "list_price", "discount_pct", "order_value", "city_tier") else (v or None)) for k, v in zip(head, row)})
        total += 1
    nxt = offset + limit if offset + limit < total else None
    return JSONResponse({"from": str(lo), "to": str(hi), "total_orders": total, "offset": offset, "limit": limit, "next_offset": nxt,
                         "notes": DATA[s].get("notes", []) + ["One row = one order. Add format=csv to get every order in the range as one file."],
                         "orders": rows})

def summary(d, q):
    parts = [x.strip() for x in q.get("group_by", "").split(",") if x.strip()]
    if not parts:
        raise ValueError("group_by is required. Options: " + ", ".join(GROUPS))
    bad = [x for x in parts if x not in GROUPS]
    if bad:
        raise ValueError("Unknown group_by: " + ", ".join(bad) + ". Options: " + ", ".join(GROUPS))
    def mon(v, dflt):
        v = v or dflt
        try:
            y, m = v.split("-"); assert y == "2026"; m = int(m); assert 1 <= m <= 11; return m
        except Exception:
            raise ValueError(f"Bad month '{v}'. Use YYYY-MM between 2026-01 and 2026-11.")
    lo, hi = mon(q.get("from"), "2026-01"), mon(q.get("to"), "2026-11")
    if lo > hi:
        raise ValueError("from is after to.")
    cat = {s["sku_id"]: s["category"] for s in d["skus"]}
    acc = {}
    for sku, m, u, st, cod, r, dist, units, v in d["cube"]:
        if m < lo or m > hi:
            continue
        g = {"sku": sku, "category": cat[sku], "month": f"2026-{m:02d}", "utm_source": d["utm"][u] or "(none)",
             "status": d["status"][st], "payment_mode": "COD" if cod else "Prepaid"}
        key = tuple(g[x] for x in parts)
        a = acc.setdefault(key, {**{x: g[x] for x in parts}, "orders": 0, "units": 0, "order_value": 0})
        a["orders"] += dist; a["units"] += units; a["order_value"] += v
    rows = [acc[k] for k in sorted(acc)]
    return {"group_by": parts, "from": f"2026-{lo:02d}", "to": f"2026-{hi:02d}", "as_of": "2026-11-30 23:59 IST",
            "notes": d.get("notes", []) + ["order_value counts every status. Use status to separate delivered from rto, returned, cancelled and in_transit."],
            "rows": rows}


BRAND = {"name": "brand", "in": "path", "required": True, "schema": {"type": "string", "enum": ["a", "b", "c"]}, "description": "a = Kosha Naturals, b = Tiffin Tales, c = Stride Lab"}
FMT = {"name": "format", "in": "query", "required": False, "schema": {"type": "string", "enum": ["json", "csv"]}, "description": "csv returns a table you can save and attach to Claude"}
ERR = {"401": {"description": "Missing or invalid API key"}, "403": {"description": "Your key is for a different brand"}}
def op(summary, desc, params=None, ok="OK"):
    return {"get": {"summary": summary, "description": desc, "parameters": [BRAND] + (params or []), "security": [{"bearer": []}],
                    "responses": {"200": {"description": ok}, **ERR}}}
OPENAPI = {
    "openapi": "3.0.3",
    "info": {"title": "D2C Lab store API", "version": "1.0",
             "description": "The store system of three fictional D2C brands. Every request needs your API key: click **Authorize** and paste it (without the word Bearer). Data: January to November 2026."},
    "servers": [{"url": "/"}],
    "components": {"securitySchemes": {"bearer": {"type": "http", "scheme": "bearer"}}},
    "paths": {
        "/api/{brand}/data-sources": op("Where each piece of data lives", "Start here. Lists what is in this API, what is only in the Excel files, and known gaps in the data."),
        "/api/{brand}/company": op("Company profile", "Who the brand is: category, city, channels."),
        "/api/{brand}/skus": op("Products and prices", "One row per product: code (sku_id), name, category, list price and price history.", [FMT]),
        "/api/{brand}/orders": op("Orders, one row per order", "Every order in the date range: order_id, order_date, sku_id, qty, list_price, discount_pct, order_value, utm_source (last click; empty if not recorded), payment_mode, status, city_tier, customer_type. format=csv returns every order in the range as one file; JSON returns pages (limit, offset).", [
            {"name": "from", "in": "query", "required": False, "schema": {"type": "string", "default": "2026-10-01"}, "description": "First day, YYYY-MM-DD"},
            {"name": "to", "in": "query", "required": False, "schema": {"type": "string", "default": "2026-10-31"}, "description": "Last day, YYYY-MM-DD"},
            {"name": "limit", "in": "query", "required": False, "schema": {"type": "integer", "default": 500}, "description": "JSON only: orders per page, up to 5000"},
            {"name": "offset", "in": "query", "required": False, "schema": {"type": "integer", "default": 0}, "description": "JSON only: where the page starts"},
            FMT]),
        "/api/{brand}/orders/summary": op("Order totals", "Orders grouped by the columns you choose. One row = a group of orders, not one order. order_value counts every status: only status = delivered is money kept.", [
            {"name": "group_by", "in": "query", "required": True, "schema": {"type": "string", "default": "sku,utm_source,status,payment_mode,month"}, "description": "Comma-separated: sku, category, month, utm_source, status, payment_mode"},
            {"name": "from", "in": "query", "required": False, "schema": {"type": "string", "default": "2026-01"}, "description": "First month, YYYY-MM"},
            {"name": "to", "in": "query", "required": False, "schema": {"type": "string", "default": "2026-11"}, "description": "Last month, YYYY-MM"},
            FMT]),
        "/api/{brand}/files/{name}": {"get": {"summary": "Download an Excel file", "description": "Ad platform exports and the finance pack. Same files your mentor shared.",
            "parameters": [BRAND, {"name": "name", "in": "path", "required": True, "schema": {"type": "string", "enum": sorted(FILES)}}],
            "security": [{"bearer": []}], "responses": {"200": {"description": "The .xlsx file"}, **ERR}}},
    },
}
DOCS_HTML = """<!doctype html><html><head><meta charset="utf-8"><title>D2C Lab store API</title>
<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/swagger-ui-dist@5/swagger-ui.css"></head>
<body><div id="ui"></div><script src="https://cdn.jsdelivr.net/npm/swagger-ui-dist@5/swagger-ui-bundle.js"></script>
<script>SwaggerUIBundle({url:"/openapi.json",dom_id:"#ui",persistAuthorization:true,tryItOutEnabled:true});</script></body></html>"""

async def openapi(request):
    return JSONResponse(OPENAPI)

async def docs(request):
    return HTMLResponse(DOCS_HTML)

async def home(request):
    return JSONResponse({
        "name": "D2C Lab store API", "brands": BRANDS,
        "auth": "Every /api request needs the header Authorization: Bearer <your key>",
        "endpoints": ["GET /api/{brand}/data-sources", "GET /api/{brand}/company", "GET /api/{brand}/skus",
                      "GET /api/{brand}/orders?from=2026-10-01&to=2026-10-31&format=csv  (one row per order)",
                      "GET /api/{brand}/orders/summary?group_by=sku,utm_source,status,payment_mode,month&from=2026-01&to=2026-11",
                      "GET /api/{brand}/files/{google-ads-export.xlsx|meta-ads-export.xlsx|finance-pack.xlsx}",
                      "Brewnest partner systems: GET /systems"],
        "tip": "Add &format=csv (or ?format=csv) to get a table as CSV.", "docs": "/docs (try every request in the browser)"})

async def health(request):
    return JSONResponse({"ok": True})

# ---- Brewnest's partner systems: each is a different company with its own key.
SYSTEMS = {
    "courier": dict(name="Rapidroute Express (courier partner)", key="rr_live_8KqT2vXp", file="d-shipments", date="order_date",
                    one_row="One Brewnest order we picked up: was it delivered, refused at the door and sent back (RTO), or delivered and later returned by the customer? For COD, the cash we collected and when we paid it to Brewnest.",
                    path="shipments"),
}
SYS_CACHE = {}

def sys_rows(f):
    if f not in SYS_CACHE:
        with gzip.open(D / f"{f}.csv.gz", "rt", newline="") as fh:
            r = list(csv.reader(fh)); SYS_CACHE[f] = (r[0], r[1:])
    return SYS_CACHE[f]

async def system(request):
    sysname, what = request.path_params["system"], request.path_params["what"]
    cfg = SYSTEMS.get(sysname)
    if not cfg:
        return err(404, "not_found", "Unknown system. Try /courier.")
    h = request.headers.get("authorization", "")
    if not h:
        return err(401, "unauthorized", f"{cfg['name']}: missing API key. Send header: Authorization: Bearer <key>")
    key = h[7:].strip() if h.lower().startswith("bearer ") else h.strip()
    if key.lower() == "brewnest123":  # simple key read out in class
        key = SYSTEMS["courier"]["key"]
    owner = next((k for k, v in SYSTEMS.items() if v["key"] == key), None)
    if owner is None:
        return err(401, "unauthorized", f"{cfg['name']}: invalid API key")
    if owner != sysname:
        return err(403, "forbidden", f"This key belongs to {SYSTEMS[owner]['name']}. It can't read {cfg['name']} data.")
    if what != "v1/" + cfg["path"]:
        return err(404, "not_found", f"{cfg['name']} has one endpoint: GET /{sysname}/v1/{cfg['path']}")
    head, rows = sys_rows(cfg["file"])
    q = request.query_params; i = head.index(cfg["date"])
    for v in (q.get("from"), q.get("to")):
        if v:
            try: dt.date.fromisoformat(v)
            except Exception: return err(400, "bad_request", f"Bad date '{v}'. Use YYYY-MM-DD.")
    lo, hi = q.get("from", "0000"), q.get("to", "9999")
    sel = [r for r in rows if lo <= r[i] <= hi]
    for col in ("order_id", "sku"):
        if q.get(col) and col in head:
            j = head.index(col); sel = [r for r in sel if r[j] == q.get(col)]
    if q.get("format") == "csv":
        buf = io.StringIO(); w = csv.writer(buf); w.writerow(head); w.writerows(sel)
        return Response(buf.getvalue(), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="brewnest-{cfg["path"]}.csv"'})
    try:
        limit = int(q.get("limit", 100)); offset = int(q.get("offset", 0)); assert 1 <= limit <= 5000 and offset >= 0
    except Exception:
        return err(400, "bad_request", "limit must be 1 to 5000 and offset 0 or more.")
    return JSONResponse({"system": cfg["name"], "one_row_is": cfg["one_row"], "total": len(sel), "offset": offset, "limit": limit,
                         "next_offset": offset + limit if offset + limit < len(sel) else None,
                         "rows": [dict(zip(head, r)) for r in sel[offset:offset + limit]],
                         "tip": "Filter with from/to (YYYY-MM-DD), order_id or sku. Add format=csv to get every row as one file."})

async def systems_home(request):
    return JSONResponse({"systems": {k: {"who": v["name"], "endpoint": f"GET /{k}/v1/{v['path']}?from=2026-10-01&to=2026-10-31&format=csv",
                                         "one_row_is": v["one_row"]} for k, v in SYSTEMS.items()},
                         "auth": "Each system has its own key: Authorization: Bearer <key>",
                         "courier_docs": "/courier/docs (get a token, then try the request in the browser)",
                         "courier_token": "POST /courier/v1/token with client_id and client_secret"})


# ---- Courier: token endpoint + its own Swagger page
COURIER_CLIENT = {"client_id": "brewnest", "client_secret": "rr_secret_K7m2Qp9X"}

async def courier_token(request):
    cid = sec = None
    ctype = request.headers.get("content-type", "")
    try:
        if "json" in ctype:
            b = await request.json(); cid, sec = b.get("client_id"), b.get("client_secret")
        else:
            f = await request.form(); cid, sec = f.get("client_id"), f.get("client_secret")
    except Exception:
        pass
    h = request.headers.get("authorization", "")
    if (not cid) and h.lower().startswith("basic "):
        import base64
        try: cid, sec = base64.b64decode(h[6:]).decode().split(":", 1)
        except Exception: pass
    if not cid or not sec:
        return err(400, "bad_request", "Send client_id and client_secret (form fields or JSON).")
    if cid != COURIER_CLIENT["client_id"] or sec != COURIER_CLIENT["client_secret"]:
        return err(401, "invalid_client", "Rapidroute Express: wrong client_id or client_secret")
    return JSONResponse({"access_token": SYSTEMS["courier"]["key"], "token_type": "Bearer", "expires_in": 86400,
                         "how_to_use": "Send header  Authorization: Bearer <access_token>  on every request"})

COURIER_OPENAPI = {
    "openapi": "3.0.3",
    "info": {"title": "Rapidroute Express: shipments API", "version": "1.0",
             "description": "The courier partner's system. Step 1: POST /courier/v1/token with your client_id and client_secret to get an access token. Step 2: click **Authorize**, paste the token, and call GET /courier/v1/shipments."},
    "servers": [{"url": "/"}],
    "components": {"securitySchemes": {"bearer": {"type": "http", "scheme": "bearer"}}},
    "paths": {
        "/courier/v1/token": {"post": {"summary": "Step 1: get an access token",
            "requestBody": {"required": True, "content": {"application/json": {"schema": {"type": "object", "required": ["client_id", "client_secret"],
                "properties": {"client_id": {"type": "string", "example": "brewnest"}, "client_secret": {"type": "string", "example": "your secret"}}}}}},
            "responses": {"200": {"description": "access_token to use as Bearer"}, "401": {"description": "Wrong client_id or client_secret"}}}},
        "/courier/v1/shipments": {"get": {"summary": "Step 2: shipments, one row per order we picked up",
            "description": SYSTEMS["courier"]["one_row"], "security": [{"bearer": []}],
            "parameters": [
                {"name": "from", "in": "query", "schema": {"type": "string", "default": "2026-10-01"}, "description": "First order date, YYYY-MM-DD"},
                {"name": "to", "in": "query", "schema": {"type": "string", "default": "2026-10-31"}, "description": "Last order date, YYYY-MM-DD"},
                {"name": "order_id", "in": "query", "schema": {"type": "string"}, "description": "One order, e.g. D0107559"},
                {"name": "format", "in": "query", "schema": {"type": "string", "enum": ["json", "csv"], "default": "csv"}, "description": "csv = every row as one file to save and give to Claude"},
                {"name": "limit", "in": "query", "schema": {"type": "integer", "default": 100}, "description": "JSON only"},
                {"name": "offset", "in": "query", "schema": {"type": "integer", "default": 0}, "description": "JSON only"}],
            "responses": {"200": {"description": "Shipments"}, "401": {"description": "Missing or invalid token"}}}},
    },
}
COURIER_DOCS_HTML = DOCS_HTML.replace("/openapi.json", "/courier/openapi.json").replace("D2C Lab store API", "Rapidroute Express API")

async def courier_openapi(request):
    return JSONResponse(COURIER_OPENAPI)

async def courier_docs(request):
    return HTMLResponse(COURIER_DOCS_HTML)

async def endpoint(request):
    s, what = request.path_params["brand"], request.path_params["what"]
    bad = auth(request, s)
    if bad:
        return bad
    d = DATA[s]
    if what == "data-sources":
        src = json.loads(json.dumps(d["sources"]))
        for f in src.get("in_excel_files_only", []):
            f.pop("download", None)
            f["get_it"] = f"GET /api/{s}/files/{f['file']}"
        src["how_to_use_files_with_claude"] = "Download the files and attach them to your Claude chat."
        return out(request, src, [])
    if what == "company":
        return out(request, d["company"], [d["company"]])
    if what == "skus":
        rows = [{"sku_id": x["sku_id"], "name": x["name"], "category": x["category"], "list_price": x["list_price"],
                 "price_history": " -> ".join(f"{h['from']}: {h['list_price']}" for h in x["price_history"])} for x in d["skus"]]
        return out(request, rows)
    if what == "orders":
        try:
            return orders(s, request.query_params)
        except ValueError as e:
            return err(400, "bad_request", str(e))
    if what == "orders/summary":
        try:
            body = summary(d, request.query_params)
        except ValueError as e:
            return err(400, "bad_request", str(e))
        return out(request, body, body["rows"])
    if what.startswith("files/"):
        name = what[6:]
        if name not in FILES:
            return err(404, "not_found", "Files: " + ", ".join(sorted(FILES)))
        return FileResponse(D / f"{s}-{name}", filename=f"{BRANDS[s].replace(' ', '-')}-{name}")
    return err(404, "not_found", "Unknown endpoint. GET / lists them.")

app = Starlette(routes=[Route("/", home), Route("/docs", docs), Route("/openapi.json", openapi), Route("/health", health), Route("/api/{brand}/{what:path}", endpoint), Route("/systems", systems_home), Route("/courier/v1/token", courier_token, methods=["POST"]), Route("/courier/docs", courier_docs), Route("/courier/openapi.json", courier_openapi), Route("/{system}/{what:path}", system)])
