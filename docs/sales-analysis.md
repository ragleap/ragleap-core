# Sales analysis

Totals, periods, growth, top products and top customers from the rows of a connected data source. It is off by default.

This helps an operator see how sales are going and check each number against the data. Plain code does all the math, with exact decimals. No model writes or runs code, and nothing is sent anywhere.

## Switch it on

    SALES_ANALYSIS_ENABLED=true

Restart the app after you set it.

## Use it

`POST /integrations/ID/sales-analysis` (admin role, like syncing a data source). It reads all rows of the data source with the connector's read-only fetch call, then analyzes them. Any connector that returns rows works (CSV, Shopify, Google Sheets, CRM and others). Body fields, all optional:

- `mapping`: the column names, for example date, amount, product, customer, currency. Without it the columns are found by common names such as order_date, total, product, email (spaces and dashes count as underscores).
- `period`: day, week, month (default), quarter or year.
- `top_n`: how many top products and customers (default 5, at most 20).
- `currency`: required when the rows have more than one currency.
- `date_order`: ymd (default), dmy or mdy, for dates like 31/12/2025. Dates like 2025-12-31 always work.
- `mask_customers`: true by default. Emails and names are shown as a***@d***.com or An***.

## What you get

Total, number of orders, average, refunds (negative amounts), the total per period with the change and percent against the period before, the top products and customers with their share, the largest single orders, a chart series (labels and values), and counts of the rows that were skipped and why.

Every figure comes with the numbers of the source rows behind it (the first five rows of each group; 1 is the first row as fetched), so a person can check it against the data.

## Limits

- At most 50000 rows. If there are more, filter at the source first.
- Rows without a usable date or amount are skipped and counted. The latest period may be incomplete.
- Amounts like 1,234.50, $1,234.50, (12.00) and 12,50 are understood. Anything else is skipped.
- A column that looks like a secret (password, token and similar) cannot be used.
- Only the mapped columns are read. Nothing is written to the data source.
- Scheduled reports use the same read-only analysis at execution time, not a model or cached report. See below.

## Scheduled sales reports

Enable `SALES_ANALYSIS_ENABLED=true`, `REPORT_TEMPLATES_ENABLED=true`,
`OFFICE_FILES_ENABLED=true`, `SCHEDULED_SALES_REPORTS_ENABLED=true` and the
existing scheduler (`SCHEDULER_ENABLED=true`). All are off by default.

Create an admin-only proactive trigger with a prompt beginning exactly with
`sales-report:` followed by JSON. For example, POST /proactive-triggers:

    {"name":"Weekly sales","role":"researcher","cron":"0 9 * * mon","timezone":"Asia/Kolkata","prompt":"sales-report:{\"source_id\":\"00000000-0000-0000-0000-000000000001\",\"period\":\"week\",\"currency\":\"INR\"}"}

Replace the example UUID with your own connected data source ID. The supported
options are source_id, mapping, period, currency and date_order. The existing
schedule claims each run once. The report reads the source in the current tenant,
uses exact decimal sales analysis, and submits two separately approved actions:
an owner notification with the summary, and a Word file (downloadable through the
existing owner-only office file route) with a locally generated chart. Both go
through the central gate, even in full mode; nothing is sent if autonomy is off.
The report includes the most recent 12 available periods, totals across all
returned rows, refunds and skipped-row counts, and warns that the latest period
may be incomplete. Customer details and raw source rows are not sent. The
chart is a picture generated only from validated numeric data; its exact values
are also in a table. No arbitrary images, file paths or code are accepted.
A disabled or invalid scheduled sales report does not fall back to a model.
This is a periodic snapshot, not a streaming live dashboard.
