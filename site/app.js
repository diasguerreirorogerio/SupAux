// Comportamento do site: planos/compra, retorno do pagamento e painel do cliente.
// Todo texto vindo do servidor entra na página como texto puro (textContent), nunca como HTML.
(function () {
  "use strict";
  var cfg = window.SUPAUX_SITE || {};
  var api = cfg.apiBase || "";
  var TOKEN_KEY = "supaux_sessao";

  function $(id) { return document.getElementById(id); }
  function el(tag, text, cls) {
    var node = document.createElement(tag);
    if (text !== undefined && text !== null) node.textContent = text;
    if (cls) node.className = cls;
    return node;
  }
  function brl(value) { return Number(value).toLocaleString("pt-BR", { style: "currency", currency: "BRL" }); }
  function dateBr(iso) { return iso ? iso.slice(0, 10).split("-").reverse().join("/") : ""; }
  function show(node, message) { node.textContent = message; node.hidden = !message; }
  function token() { try { return sessionStorage.getItem(TOKEN_KEY) || ""; } catch (e) { return ""; } }
  function saveToken(value) {
    try { value ? sessionStorage.setItem(TOKEN_KEY, value) : sessionStorage.removeItem(TOKEN_KEY); } catch (e) { /* sem armazenamento */ }
  }

  function call(method, path, body, auth) {
    var headers = { "Content-Type": "application/json" };
    if (auth) headers.Authorization = "Bearer " + token();
    return fetch(api + path, { method: method, headers: headers, body: body ? JSON.stringify(body) : undefined })
      .then(function (res) {
        return res.json().catch(function () { return {}; }).then(function (data) {
          if (!res.ok) {
            var detail = typeof data.detail === "string" ? data.detail
              : (res.status === 422 ? "Confira os dados informados." : "Não foi possível concluir (erro " + res.status + ").");
            var error = new Error(detail);
            error.status = res.status;
            throw error;
          }
          return data;
        });
      }, function () { throw new Error("Sem conexão com o servidor. Tente de novo."); });
  }

  function busy(button, working) { button.disabled = working; }

  // ------------------------------- rodapé e download ------------------------------- //
  if (cfg.contato) {
    var contact = $("contact");
    if (contact) {
      var mail = el("a", cfg.contato);
      mail.href = "mailto:" + cfg.contato;
      contact.textContent = "Dúvidas e vendas: ";
      contact.appendChild(mail);
    }
  }
  // Dados da empresa (config.js) nos textos jurídicos: entram como texto puro.
  var company = cfg.empresa || {};
  Array.prototype.forEach.call(document.querySelectorAll("[data-empresa]"), function (node) {
    var value = company[node.getAttribute("data-empresa")];
    if (value) { node.textContent = value; }
  });
  var download = $("download");
  if (download && cfg.downloadUrl) download.href = cfg.downloadUrl;

  // ---------------------------------- planos ---------------------------------- //
  function plansPage() {
    var box = $("plans"), form = $("buy"), prices = {};
    function total() {
      var plan = form.plano.value, period = form.periodo.value, seats = parseInt(form.vagas.value, 10) || 0;
      var unit = prices[plan] && prices[plan][period];
      $("total").textContent = unit && seats > 0 ? "Total: " + brl(unit * seats) + " (" + seats + " × " + brl(unit) + ")" : "";
    }
    call("GET", "/v1/planos").then(function (data) {
      prices = data.planos;
      box.textContent = "";
      Object.keys(prices).forEach(function (plan) {
        var card = el("article", null, "card");
        card.appendChild(el("h2", plan.charAt(0).toUpperCase() + plan.slice(1)));
        Object.keys(prices[plan]).forEach(function (period) {
          var line = el("p", null, "price");
          line.appendChild(document.createTextNode(brl(prices[plan][period])));
          line.appendChild(el("small", " por analista, " + period));
          card.appendChild(line);
        });
        box.appendChild(card);
        form.plano.appendChild(new Option(plan.charAt(0).toUpperCase() + plan.slice(1), plan));
      });
      form.hidden = false;
      total();
    }).catch(function (error) {
      box.textContent = "";
      box.appendChild(el("p", error.status === 503
        ? "A contratação online não está disponível no momento. Fale com a gente."
        : error.message, "muted"));
    });
    ["plano", "periodo", "vagas"].forEach(function (name) { form[name].addEventListener("input", total); });
    form.addEventListener("submit", function (event) {
      event.preventDefault();
      var button = form.querySelector("button"), error = $("buy-error");
      show(error, ""); busy(button, true);
      call("POST", "/v1/pedidos", {
        cliente: form.cliente.value.trim(), email: form.email.value.trim(), plano: form.plano.value,
        vagas: parseInt(form.vagas.value, 10), periodo: form.periodo.value
      }).then(function (order) {
        window.location.href = order.link;
      }).catch(function (err) { show(error, err.message); busy(button, false); });
    });
  }

  // ------------------------------- retorno do pagamento ------------------------------- //
  function returnPage() {
    var box = $("status"), id = new URLSearchParams(window.location.search).get("pedido");
    if (!id) { box.textContent = ""; box.appendChild(el("p", "Pedido não informado.")); return; }
    var tries = 0;
    function poll() {
      call("GET", "/v1/pedidos/" + encodeURIComponent(id)).then(function (order) {
        box.textContent = "";
        if (order.status === "pago") {
          box.appendChild(el("h2", "Pagamento confirmado"));
          box.appendChild(el("p", "Sua chave de licença:"));
          box.appendChild(el("p", order.chave, "price"));
          box.appendChild(el("p", "Válida até " + dateBr(order.validade) + ". Guarde esta chave: ela ativa o SupAux (/licenca ativar) e dá acesso à sua conta."));
          var link = el("a", "Ir para minha conta", "btn");
          link.href = "/conta/";
          box.appendChild(link);
        } else if (order.status === "reembolsado" || order.status === "falhou") {
          box.appendChild(el("p", "Este pagamento não foi concluído. Se acha que é um engano, fale com a gente."));
        } else {
          box.appendChild(el("p", "Aguardando a confirmação do pagamento (" + brl(order.valor) + ")…"));
          if (++tries < 60) setTimeout(poll, 5000);
        }
      }).catch(function (err) { box.textContent = ""; box.appendChild(el("p", err.message)); });
    }
    poll();
  }

  // --------------------------------- painel do cliente --------------------------------- //
  function accountPage() {
    var login = $("login"), dash = $("dashboard"), renew = $("renew");

    function fill(data) {
      login.hidden = true; dash.hidden = false;
      $("who").textContent = data.cliente;
      var summary = $("summary"); summary.textContent = "";
      var list = el("dl", null, "facts");
      var state = el("span", data.situacao === "ativa" && data.dias_restantes >= 0 ? "Ativa" : (data.situacao !== "ativa" ? "Suspensa" : "Vencida"),
        "pill " + (data.situacao === "ativa" && data.dias_restantes >= 0 ? "ok" : "bad"));
      [["Situação", state], ["Chave", data.chave], ["Plano", data.plano], ["Analistas contratados", String(data.vagas)],
       ["Válida até", dateBr(data.validade) + (data.dias_restantes >= 0 ? " (" + data.dias_restantes + " dia(s))" : " (venceu há " + (-data.dias_restantes) + " dia(s))")]]
        .forEach(function (row) {
          list.appendChild(el("dt", row[0]));
          var dd = el("dd"); dd.appendChild(typeof row[1] === "string" ? document.createTextNode(row[1]) : row[1]); list.appendChild(dd);
        });
      summary.appendChild(list);
      renew.vagas.value = data.vagas;
      renew.querySelector("button").hidden = !data.pagamento_disponivel;
      $("renew-note").textContent = data.pagamento_disponivel ? "A renovação soma o período ao que ainda resta da licença."
        : "A renovação online não está disponível para este plano. Fale com a gente.";
      var people = $("analysts"); people.textContent = "";
      if (!data.analistas_ativos.length) people.appendChild(el("li", "Ninguém usou nos últimos 30 dias.", "muted"));
      data.analistas_ativos.forEach(function (name) { people.appendChild(el("li", name)); });
      var body = $("orders").querySelector("tbody"); body.textContent = "";
      data.pedidos.forEach(function (order) {
        var row = el("tr");
        [dateBr(order.criado), order.tipo === "nova" ? "Compra" : "Renovação", order.periodo, brl(order.valor), order.status]
          .forEach(function (cell) { row.appendChild(el("td", cell)); });
        body.appendChild(row);
      });
      if (!data.pedidos.length) { var empty = el("tr"); var cell = el("td", "Nenhum pagamento por aqui ainda."); cell.colSpan = 5; empty.appendChild(cell); body.appendChild(empty); }
    }

    function load() {
      call("GET", "/portal/minha-licenca", null, true).then(fill).catch(function () {
        saveToken(""); login.hidden = false; dash.hidden = true;
      });
    }

    login.addEventListener("submit", function (event) {
      event.preventDefault();
      var button = login.querySelector("button"), error = $("login-error");
      show(error, ""); busy(button, true);
      call("POST", "/portal/entrar", { chave: login.chave.value.trim(), email: login.email.value.trim() })
        .then(function (data) { saveToken(data.token); login.reset(); load(); })
        .catch(function (err) { show(error, err.message); })
        .then(function () { busy(button, false); });
    });
    renew.addEventListener("submit", function (event) {
      event.preventDefault();
      var button = renew.querySelector("button"), error = $("renew-error");
      show(error, ""); busy(button, true);
      call("POST", "/portal/renovar", { periodo: renew.periodo.value, vagas: parseInt(renew.vagas.value, 10) || null }, true)
        .then(function (order) { window.location.href = order.link; })
        .catch(function (err) { show(error, err.message); busy(button, false); });
    });
    $("logout").addEventListener("click", function () { saveToken(""); window.location.reload(); });
    $("file").addEventListener("click", function () {
      fetch(api + "/portal/licenca.json", { headers: { Authorization: "Bearer " + token() } })
        .then(function (res) { return res.ok ? res.text() : res.json().then(function (d) { throw new Error(d.detail || "Falha ao gerar o arquivo."); }); })
        .then(function (text) {
          var url = URL.createObjectURL(new Blob([text], { type: "application/json" }));
          var link = document.createElement("a"); link.href = url; link.download = "licenca.json";
          document.body.appendChild(link); link.click(); link.remove(); URL.revokeObjectURL(url);
        }).catch(function (err) { show($("renew-error"), err.message); });
    });
    if (token()) load();
  }

  // ------------------------------- painel do fornecedor ------------------------------- //
  function adminPage() {
    var ADMIN_KEY = "supaux_admin";
    var login = $("admin-login"), panel = $("admin-panel");
    function adminToken() { try { return sessionStorage.getItem(ADMIN_KEY) || ""; } catch (e) { return ""; } }
    function saveAdmin(value) {
      try { value ? sessionStorage.setItem(ADMIN_KEY, value) : sessionStorage.removeItem(ADMIN_KEY); } catch (e) { /* sem armazenamento */ }
    }
    function rows(tableId, list, cells) {
      var body = $(tableId).querySelector("tbody");
      body.textContent = "";
      if (!list.length) {
        var empty = el("tr"), cell = el("td", "Nada por aqui.", "muted");
        cell.colSpan = $(tableId).querySelectorAll("th").length;
        empty.appendChild(cell); body.appendChild(empty); return;
      }
      list.forEach(function (item) {
        var row = el("tr");
        cells(item).forEach(function (value) { row.appendChild(el("td", value)); });
        body.appendChild(row);
      });
    }
    function stat(label, value, note) {
      var box = el("div", null, "card stat");
      box.appendChild(el("strong", value));
      box.appendChild(el("span", label));
      if (note) box.appendChild(el("small", note, "muted"));
      return box;
    }
    function fill(data) {
      login.hidden = true; panel.hidden = false;
      $("admin-when").textContent = "Atualizado em " + dateBr(data.gerado) + " " + data.gerado.slice(11, 16);
      var lic = data.licencas, sales = data.vendas, trials = data.testes, stats = $("admin-stats");
      stats.textContent = "";
      stats.appendChild(stat("licenças ativas", String(lic.ativas), lic.vencidas + " vencida(s), " + lic.suspensas + " suspensa(s)"));
      stats.appendChild(stat("vagas em uso", lic.vagas_em_uso + " de " + lic.vagas_contratadas));
      stats.appendChild(stat("vendido no total", brl(sales.total_centavos / 100), sales.pedidos_pagos + " pedido(s), ticket médio " + brl(sales.ticket_medio_centavos / 100)));
      stats.appendChild(stat("testes convertidos", trials.taxa_conversao.toLocaleString("pt-BR") + "%", trials.convertidos + " de " + trials.total + " · " + trials.ultimos_30_dias + " teste(s) em 30 dias"));
      rows("admin-expiring", data.vencendo, function (r) {
        return [r.cliente, r.email, r.plano, String(r.vagas), dateBr(r.validade), String(r.dias)];
      });
      rows("admin-sales", sales.por_mes.slice().reverse(), function (m) {
        return [m.mes.slice(5) + "/" + m.mes.slice(0, 4), String(m.pedidos), brl(m.centavos / 100)];
      });
      rows("admin-versions", data.versoes, function (v) { return [v.versao, String(v.analistas)]; });
    }
    function load() {
      return fetch(api + "/admin/resumo", { headers: { Authorization: "Bearer " + adminToken() } })
        .then(function (res) {
          return res.json().catch(function () { return {}; }).then(function (data) {
            if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Erro " + res.status + ".");
            return data;
          });
        }, function () { throw new Error("Sem conexão com o servidor. Tente de novo."); })
        .then(fill);
    }
    login.addEventListener("submit", function (event) {
      event.preventDefault();
      var button = login.querySelector("button"), error = $("admin-error");
      show(error, ""); busy(button, true);
      saveAdmin(login.token.value.trim());
      load().then(function () { login.reset(); })
        .catch(function (err) { saveAdmin(""); show(error, err.message); })
        .then(function () { busy(button, false); });
    });
    $("admin-logout").addEventListener("click", function () { saveAdmin(""); window.location.reload(); });
    if (adminToken()) load().catch(function () { saveAdmin(""); });
  }

  var page = document.body.getAttribute("data-page");
  if (page === "planos") plansPage();
  else if (page === "retorno") returnPage();
  else if (page === "conta") accountPage();
  else if (page === "admin") adminPage();
})();
