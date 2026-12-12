SELECT ym, SUM(net_sales) AS turnover
FROM v_daily_store_sales
GROUP BY ym
ORDER BY ym
