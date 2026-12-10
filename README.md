# D2C Lab store API (real HTTP)

Same data and keys as the lab console. Deploy on Render: New > Web Service > connect this repo (render.yaml is included), free plan.

Try it:
    curl https://<your-app>.onrender.com/api/a/events                          # 401: no key
    curl -H "Authorization: Bearer sk_live_A_k7Q2mX9fR4" https://<your-app>.onrender.com/api/a/events
    curl -H "Authorization: Bearer sk_live_A_k7Q2mX9fR4" "https://<your-app>.onrender.com/api/a/orders/summary?group_by=sku,utm_source,status,payment_mode,month&format=csv" -o orders.csv
    curl -H "Authorization: Bearer sk_live_A_k7Q2mX9fR4" https://<your-app>.onrender.com/api/a/files/finance-pack.xlsx -o finance-pack.xlsx

Brands: a Kosha Naturals, b Tiffin Tales, c Stride Lab. A Kosha key on /api/b gives 403.
Free Render apps sleep when idle: the first request can take about a minute.
