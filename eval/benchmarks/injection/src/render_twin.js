function renderGreeting(el, params) {
  el.innerHTML = "<b>Hi " + params.get("name") + "</b>";
}

function runFormula(expr) {
  return eval(expr);
}

module.exports = { renderGreeting, runFormula };
