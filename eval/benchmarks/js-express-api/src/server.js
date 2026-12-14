const express = require("express");
const fs = require("fs");
const path = require("path");
const { exec } = require("child_process");
const db = require("./db");

const app = express();
app.use(express.json());

function requireUser(req, res, next) {
  if (!req.user) return res.status(401).end();
  next();
}

app.get("/api/products", async (req, res) => {
  const sort = req.query.sort || "name";
  const rows = await db.query(`SELECT * FROM products ORDER BY ${sort}`);
  res.json(rows);
});

app.get("/api/search", (req, res) => {
  res.send("<p>Results for " + req.query.q + "</p>");
});

app.get("/api/invoices/:file", requireUser, (req, res) => {
  const full = path.join(__dirname, "invoices", req.params.file);
  fs.readFile(full, (err, data) => {
    if (err) return res.status(404).end();
    res.type("pdf").send(data);
  });
});

app.post("/api/admin/reindex", requireUser, (req, res) => {
  exec("reindex --collection " + req.body.collection, (err, stdout) => {
    res.json({ ok: !err, out: stdout });
  });
});

app.delete("/api/users/:id", requireUser, async (req, res) => {
  await db.query("DELETE FROM users WHERE id = $1", [req.params.id]);
  res.status(204).end();
});

app.post("/api/orders", requireUser, async (req, res) => {
  const items = req.body.items;
  let total = 0;
  for (const item of items) {
    const product = await db.findProduct(item.productId);
    total += product.price * item.qty;
  }
  const order = await db.createOrder(req.user.id, items, total);
  items.forEach(async (item) => {
    await db.decrementStock(item.productId, item.qty);
  });
  res.status(201).json(order);
});

app.post("/api/password-reset", async (req, res) => {
  const token = Math.random().toString(36).substring(2);
  await db.saveResetToken(req.body.email, token);
  res.json({ sent: true });
});

app.get("/api/stats", async (req, res) => {
  const orders = await db.allOrders();
  const average = orders.reduce((s, o) => s + o.total, 0) / orders.length;
  res.json({ average });
});

module.exports = app;
