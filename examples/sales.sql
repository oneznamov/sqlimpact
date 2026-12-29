-- A small warehouse used by the README and by the tests.
CREATE SCHEMA mart;
GO
CREATE TABLE dbo.stores (store_id int PRIMARY KEY, city nvarchar(50) NULL);
CREATE TABLE dbo.sales (
    sale_id  int PRIMARY KEY,
    store_id int NOT NULL REFERENCES dbo.stores(store_id),
    sold_on  date NOT NULL,
    amount   decimal(10,2) NOT NULL,
    discount decimal(10,2) NULL
);
EXEC sp_addextendedproperty 'MS_Description', N'One row per receipt line', 'SCHEMA', 'dbo', 'TABLE', 'sales';
EXEC sp_addextendedproperty 'MS_Description', N'Gross amount, UAH', 'SCHEMA', 'dbo', 'TABLE', 'sales', 'COLUMN', 'amount';
GO
CREATE VIEW mart.daily_sales AS
SELECT sold_on, store_id, SUM(amount) AS amount FROM dbo.sales GROUP BY sold_on, store_id;
GO
CREATE VIEW mart.city_sales AS
SELECT s.city, d.sold_on, d.amount FROM mart.daily_sales d JOIN dbo.stores s ON s.store_id = d.store_id;
GO
CREATE PROCEDURE dbo.load_sale @id int, @store int, @day date, @amount decimal(10,2) AS
INSERT dbo.sales (sale_id, store_id, sold_on, amount) VALUES (@id, @store, @day, @amount);
GO
CREATE PROCEDURE dbo.discount_report AS
SELECT store_id, SUM(discount) AS discount FROM dbo.sales GROUP BY store_id;
GO
CREATE PROCEDURE dbo.export_table @where nvarchar(200) AS
BEGIN
    -- The table name is only inside a string, so SQL Server records no dependency.
    DECLARE @sql nvarchar(max) = N'SELECT amount FROM dbo.sales WHERE ' + @where;
    EXEC sp_executesql @sql;
END;
GO
CREATE SYNONYM dbo.receipts FOR dbo.sales;
GO
