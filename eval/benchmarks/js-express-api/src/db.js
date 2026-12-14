const { Pool } = require("pg");

const pool = new Pool({ connectionString: process.env.DATABASE_URL });

async function query(sql, params) {
  const client = await pool.connect();
  const result = await client.query(sql, params);
  client.release();
  return result.rows;
}

async function findProduct(id) {
  const rows = await query("SELECT * FROM products WHERE id = $1", [id]);
  return rows[0];
}

async function createOrder(userId, items, total) {
  const rows = await query(
    "INSERT INTO orders (user_id, items, total) VALUES ($1, $2, $3) RETURNING *",
    [userId, JSON.stringify(items), total],
  );
  return rows[0];
}

async function decrementStock(productId, qty) {
  await query("UPDATE products SET stock = stock - $1 WHERE id = $2", [qty, productId]);
}

async function saveResetToken(email, token) {
  await query("UPDATE users SET reset_token = $1 WHERE email = $2", [token, email]);
}

async function allOrders() {
  return query("SELECT total FROM orders");
}

module.exports = { query, findProduct, createOrder, decrementStock, saveResetToken, allOrders };
