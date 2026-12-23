Data: sales of a UK online gift shop, 1 December 2009 to 9 December 2011. One row = one product on one invoice. Money is in pounds (£).

Row types
- Cancelled: invoice starts with 'C'. Quantity is negative.
- Accounting entry: invoice starts with 'A' (bad debt). Not a sale. Always leave these out.
- Sale: every other invoice, with quantity > 0 and price > 0.
- Rows with price = 0 are stock corrections or free items. They are not sales and not orders.

Meanings
- Revenue = SUM(quantity * price) over all rows except invoices starting with 'A'. This already subtracts cancelled orders, because their quantity is negative.
- Order = one distinct invoice among the sale rows. Cancelled invoices are not orders.
- Average order value = SUM(quantity * price) of the sale rows / number of orders.
- Units sold = SUM(quantity) of the sale rows.
- Customer = customer_id. Leave out rows where customer_id is empty in any question about customers.
- Repeat customer = a customer with 2 or more orders.
- New customer in a month = a customer whose first ever order is in that month.
- Cancellation rate = cancelled invoices / (cancelled invoices + orders).
- Product = stock_code. Real products have a stock_code that starts with 5 digits. Leave out other codes (POST, DOT, M, D, fees, vouchers) in questions about products. Group by stock_code only. To show a name, use the most common description among the sale rows: mode(description) FILTER (WHERE price > 0 AND quantity > 0). Other rows hold staff notes like 'damaged' or 'missing' in the description.

Watch out
- December 2011 has only 9 days of data, so it looks low.
- December 2009 is the first month, so almost every customer looks "new" then.
- The data has no costs, profit, stock levels, customer names, ages, genders, reviews or marketing data.
