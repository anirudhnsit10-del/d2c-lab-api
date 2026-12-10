"""D2C Lab store API: real HTTP version of the lab console. Same data, same keys."""
import csv, io, json, os
from pathlib import Path
from starlette.applications import Starlette
from starlette.responses import JSONResponse, Response, FileResponse, HTMLResponse
from starlette.routing import Route

D = Path(__file__).parent / "data"
BRANDS = {"a": "Kosha Naturals", "b": "Tiffin Tales", "c": "Stride Lab"}
KEYS = {"sk_live_A_k7Q2mX9fR4": "a", "sk_live_B_p3Lw8Zt6Hn": "b", "sk_live_C_v9Ys2Dq5Jb": "c"}
DATA = {s: json.load(open(D / f"{s}.json")) for s in BRANDS}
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
                      "GET /api/{brand}/orders/summary?group_by=sku,utm_source,status,payment_mode,month&from=2026-01&to=2026-11",
                      "GET /api/{brand}/files/{google-ads-export.xlsx|meta-ads-export.xlsx|finance-pack.xlsx}"],
        "tip": "Add &format=csv (or ?format=csv) to get a table as CSV.", "docs": "/docs (try every request in the browser)"})

async def health(request):
    return JSONResponse({"ok": True})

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

app = Starlette(routes=[Route("/", home), Route("/docs", docs), Route("/openapi.json", openapi), Route("/health", health), Route("/api/{brand}/{what:path}", endpoint)])
