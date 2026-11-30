import "dotenv/config";
import mysql from "mysql2/promise";
const c = await mysql.createConnection({
  host: process.env.DB_HOST,
  port: Number(process.env.DB_PORT),
  user: process.env.DB_USER,
  password: process.env.DB_PASSWORD,
  database: process.env.DB_NAME,
});
const [schema] = await c.query("SHOW COLUMNS FROM prop_customer_subject");
console.log(JSON.stringify(schema, null, 2));
const [rows] = await c.query("SELECT * FROM prop_customer_subject ORDER BY subject_id LIMIT 30");
console.log(JSON.stringify(rows, null, 2));
await c.end();
