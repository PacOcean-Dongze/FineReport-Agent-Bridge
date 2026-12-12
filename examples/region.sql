SELECT region_name, COUNT(DISTINCT store_id) AS store_count,
       SUM(order_cnt) AS order_count, SUM(net_sales) AS turnover
FROM v_daily_store_sales
GROUP BY region_name
ORDER BY turnover DESC
