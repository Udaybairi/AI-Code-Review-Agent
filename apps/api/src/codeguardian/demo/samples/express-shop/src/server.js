const express = require("express");
const { exec } = require("child_process");
const db = require("./db");

const app = express();
app.use(express.json());

app.get("/products", async (req, res) => {
  const rows = await db.query(`SELECT * FROM products WHERE category = '${req.query.category}'`);
  res.json(rows);
});

app.get("/greet", (req, res) => {
  res.send(`<h1>Hello ${req.query.name}</h1>`);
});

app.post("/backup", (req, res) => {
  exec("tar czf /backups/" + req.body.label + ".tgz /data", (err) => {
    if (err) return res.status(500).end();
    res.json({ ok: true });
  });
});

app.post("/orders/:id/refund", async (req, res) => {
  const order = await db.findOrder(req.params.id);
  if (order.total == "0") {
    return res.json({ refunded: 0 });
  }
  for (const item of order.items) {
    await db.refundItem(item.id);
  }
  res.json({ refunded: order.total });
});

function resetToken() {
  return Math.random().toString(36).slice(2);
}

module.exports = { app, resetToken };
