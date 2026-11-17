// Comportamentos da interface. Sem scripts embutidos no HTML, por causa da política de segurança de conteúdo.
(function () {
  const janela = document.getElementById("janela");
  document.documentElement.classList.add("js");

  // Largura/altura das barras vêm em data-* e são aplicadas aqui: assim a política de segurança
  // de conteúdo (CSP) pode proibir estilos embutidos no HTML. O valor é uma porcentagem (0 a 100).
  // As barras são decorativas: sem JavaScript, o preenchimento colorido não aparece — decisão
  // consciente, já que o percentual em texto ao lado (ex.: "37,5% pago") é a informação essencial.
  function aplicarBarras(raiz) {
    raiz.querySelectorAll("[data-largura]").forEach(function (el) {
      el.style.width = el.dataset.largura + "%";
    });
    raiz.querySelectorAll("[data-altura]").forEach(function (el) {
      el.style.height = el.dataset.altura + "%";
    });
  }
  aplicarBarras(document);

  // Confirmação antes de ações sensíveis
  document.addEventListener("submit", function (evento) {
    const mensagem = evento.target.dataset.confirmar;
    if (mensagem && !window.confirm(mensagem)) {
      evento.preventDefault();
      evento.stopImmediatePropagation();
    }
  }, true);

  document.addEventListener("click", function (evento) {
    const verSenha = evento.target.closest("[data-ver-senha]");
    if (verSenha) {
      const campo = verSenha.parentElement.querySelector("input");
      campo.type = campo.type === "password" ? "text" : "password";
      return;
    }
    if (evento.target.closest("[data-fechar-janela]") && janela) {
      janela.close();
      return;
    }
    // Linha da tabela inteira clicável; links e botões dentro dela mantêm a própria ação.
    const linha = evento.target.closest("[data-href]");
    if (linha && !evento.target.closest("a,button,input,select,label,form")) {
      window.location.href = linha.dataset.href;
      return;
    }
    // Atalhos "+7 dias" dos lembretes
    const atalho = evento.target.closest("[data-atalho-data]");
    if (atalho) {
      atalho.closest("form").querySelector("[name=data]").value = atalho.dataset.atalhoData;
    }
  });

  // Formulário de aditivo: só mostra os campos do tipo escolhido
  function ajustarAditivo(raiz) {
    const tipo = raiz.querySelector("[name=tipo]");
    if (!tipo || !raiz.querySelector("[data-campo=nova_data_fim]")) return;
    const comPrazo = tipo.value !== "valor";
    raiz.querySelector("[data-campo=nova_data_fim]").hidden = !comPrazo;
    raiz.querySelector("[data-campo=regerar_lembretes]").hidden = !comPrazo;
    raiz.querySelector("[data-campo=valor_acrescido]").hidden = tipo.value === "prazo";
  }
  ajustarAditivo(document);
  document.addEventListener("change", function (evento) {
    if (evento.target.name === "tipo") ajustarAditivo(evento.target.form);
  });

  // Pagamento: mostra o valor devedor resultante enquanto o valor é digitado
  const moeda = new Intl.NumberFormat("pt-BR", { style: "currency", currency: "BRL" });
  document.addEventListener("input", function (evento) {
    if (!evento.target.matches("[data-valor-pagamento]")) return;
    const alvo = document.getElementById("devedor-apos");
    if (!alvo) return;
    const devedor = Number(alvo.dataset.devedor);
    const valor = Number(evento.target.value) || 0;
    alvo.textContent = moeda.format(Math.round((devedor - valor) * 100) / 100);
  });

  // Abre a janela quando o formulário chega do servidor (HTMX)
  document.body.addEventListener("htmx:afterSwap", function (evento) {
    aplicarBarras(evento.detail.target);
    if (evento.detail.target.id !== "janela-conteudo") return;
    ajustarAditivo(janela);
    if (!janela.open) janela.showModal();
    const campoComErro = janela.querySelector("[aria-invalid=true]");
    const primeiro = campoComErro || janela.querySelector("input:not([type=hidden]),select,textarea");
    if (primeiro) primeiro.focus();
  });

  document.body.addEventListener("htmx:responseError", function () {
    window.alert("Não foi possível concluir a ação. Recarregue a página e tente novamente.");
  });
  document.body.addEventListener("htmx:sendError", function () {
    window.alert("Sem comunicação com o servidor. Verifique a conexão e tente novamente.");
  });
})();
