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
- Not done yet: scheduled reports, chart images, and giving the analysis to an agent as a tool. A report that goes into a Word or PowerPoint file can start from the report templates.
