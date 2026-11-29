"use strict";

for (const chart of document.querySelectorAll("[data-chart]")) {
  if (!window.Plotly) continue;
  const fallback = chart.querySelector("p");
  const { data, layout } = JSON.parse(JSON.parse(document.getElementById(chart.dataset.chart).textContent));
  Plotly.newPlot(chart, data, { height: 310, ...layout }, {
    responsive: true, displayModeBar: false, scrollZoom: false
  }).then(() => fallback?.remove()).catch(() => {});
}

const library = document.getElementById("library");
if (library) {
  const controls = document.getElementById("library-controls");
  const search = document.getElementById("search");
  const topic = document.getElementById("topic");
  const status = document.getElementById("status");
  const pager = document.querySelector(".pager");
  const previous = document.getElementById("prev");
  const next = document.getElementById("next");
  const count = document.getElementById("library-count");
  const pageNumber = document.getElementById("page-number");
  const papers = [...library.querySelectorAll("[data-paper]")].map(el => ({
    el, text: el.textContent.toLowerCase()
  }));
  const perPage = 20;
  let page = 0;

  function render() {
    const terms = search.value.toLowerCase().trim().split(/\s+/).filter(Boolean);
    const matches = papers.filter(({ el, text }) =>
      (!topic.value || el.dataset.topic === topic.value) &&
      (!status.value || el.dataset.status === status.value) &&
      terms.every(term => text.includes(term))
    );
    const pages = Math.ceil(matches.length / perPage);
    const visible = new Set(matches.slice(page * perPage, (page + 1) * perPage));
    for (const paper of papers) paper.el.hidden = !visible.has(paper);
    count.textContent = matches.length
      ? `${matches.length} ${matches.length === 1 ? "paper" : "papers"}`
      : "No papers match these filters.";
    pager.hidden = pages <= 1;
    previous.disabled = page === 0;
    next.disabled = page + 1 >= pages;
    pageNumber.textContent = `Page ${page + 1} of ${pages}`;
  }

  controls.hidden = false;
  controls.addEventListener("input", () => { page = 0; render(); });
  previous.addEventListener("click", () => { page--; render(); controls.scrollIntoView(); });
  next.addEventListener("click", () => { page++; render(); controls.scrollIntoView(); });
  render();
}
