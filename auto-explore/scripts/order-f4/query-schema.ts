import "dotenv/config";
import mysql from "mysql2/promise";
const c = await mysql.createConnection({host:process.env.DB_HOST,port:Number(process.env.DB_PORT),user:process.env.DB_USER,password:process.env.DB_PASSWORD,database:process.env.DB_NAME});
const [cols]=await c.query("SHOW COLUMNS FROM prop_part_profile");
console.log(cols.map((x:any)=>x.Field).join(","));
const [p]=await c.query("SELECT * FROM prop_part_profile ORDER BY profile_id LIMIT 30");
console.log(JSON.stringify(p,null,2));
await c.end();
