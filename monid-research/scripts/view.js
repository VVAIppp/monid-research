(() => {
  const id = key => document.getElementById(key);
  const site = id("evidence-site"), query = id("evidence-query");
  if (!site || !query) return;
  const rows = Array.from(document.querySelectorAll("[data-evidence]"));
  const entries = rows.map(row => [row, (row.id + " " + row.querySelector(".work-title").textContent).toLowerCase()]);
  const update = () => {
    const term = query.value.trim().toLowerCase();
    let n = 0;
    for (const [row, title] of entries) {
      row.hidden = (site.value && site.value !== row.dataset.site) || !title.includes(term);
      if (!row.hidden) ++n;
    }
    id("evidence-count").textContent = n ? "显示 " + n + " / " + rows.length + " 件" : "没有匹配项，请清除筛选或换个关键词";
  };
  function clear() { site.value = ""; query.value = ""; update(); }
  function manualUpdate() { id("return-filter").hidden = true; update(); }
  site.addEventListener("change", manualUpdate);
  query.addEventListener("input", manualUpdate);
  id("reset").addEventListener("click", () => { clear(); id("return-filter").hidden = true; query.focus(); });
  update();
  function reveal(hash) {
    const row = id(hash.slice(1));
    if (!row || !row.hasAttribute("data-evidence")) return;
    if (row.hidden) {
      const filter = {site: site.value, query: query.value};
      clear();
      const back = id("return-filter");
      back.hidden = false;
      back.onclick = () => {
        site.value = filter.site;
        query.value = filter.query;
        update();
        query.focus();
        back.hidden = true;
      };
    }
    row.querySelector("details").open = true;
    row.querySelector("summary").focus({preventScroll:true});
    row.scrollIntoView({block:"start"});
  }
  window.addEventListener("hashchange", () => reveal(location.hash));
  if (location.hash) reveal(location.hash);
  document.addEventListener("click", async event => {
    const a = event.target.closest(".cite");
    if (a && a.hash === location.hash) reveal(a.hash);
    const button = event.target.closest("button[data-copy-title]");
    if (!button) return;
    const title = button.dataset.copyTitle;
    button.parentNode.querySelector("textarea")?.remove();
    try {
      await navigator.clipboard.writeText(title);
      button.textContent = "已复制";
      setTimeout(() => button.textContent = "复制标题", 1600);
    } catch {
      const box = document.createElement("textarea");
      box.readOnly = true;
      box.value = title;
      box.setAttribute("aria-label", "选中标题并手动复制");
      button.parentNode.appendChild(box);
      box.focus();
      box.select();
      button.textContent = "请手动复制";
    }
  });
})();
