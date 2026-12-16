const marks = {
  phone: "M8 2h8q2 0 2 2v16q0 2-2 2H8q-2 0-2-2V4q0-2 2-2z M10 5h4 M11 19h2",
  copy: "M9 8h10q2 0 2 2v9q0 2-2 2H9q-2 0-2-2v-9q0-2 2-2z M4 16H3V3h13v2",
  connections:
    "M4 7h5m4 0h7M4 17h9m4 0h3 M13 7a2 2 0 1 1-4 0 2 2 0 1 1 4 0 M17 17a2 2 0 1 1-4 0 2 2 0 1 1 4 0",
  shield: "M12 3 4 6v5c0 5 4 9 8 11 4-2 8-6 8-11V6z M8.5 12l2.3 2.4L16 9",
  key: "M15 3a6 6 0 1 1-2 11.6L10 18H7v3H3v-4l6.6-6A6 6 0 0 1 15 3ZM16 8h.01",

  daily: "M3 4h18v16H3z M3 9h18 M9 9v11 M15 9v11 M3 14h18",
  home: "M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z",
  cube: "M12 2l9 5v10l-9 5-9-5V7z M3 7l9 5 9-5 M12 12v10 M7.5 4.5l9 5",
  stock: "M2 21V8l10-5 10 5v13z M6 21V10h12v11 M6 14h12 M6 18h12",
  orders: "M6 5h-2v16h16V5h-3 M8 3h8v4H8z M8 12h8 M8 16h5",
  ads: "M3 10l17-6v14L3 13z M6 14l2 6h4l-2-5 M15 6v10",
  chart: "M3 3v18h18 M7 16V9 M12 16V5 M17 16v-4",
  adAnalysis:
    "M3 3v18h18 M7 16v-4 M12 16V8 M17 16v-2 M18 2l1.3 3.7L23 7l-3.7 1.3L18 12l-1.3-3.7L13 7l3.7-1.3L18 2Z",
  ai: "M10 4C9 11 8 12 2 13c6 1 7 2 8 9 1-7 2-8 8-9-6-1-7-2-8-9z M19 2v6 M16 5h6",
  data: "M3 6c0-5 18-5 18 0s-18 5-18 0v12c0 5 18 5 18 0V6 M3 12c0 5 18 5 18 0",
  shop: "M4 13v8h16v-8 M2 9l2-6h16l2 6a3.34 3.34 0 0 1-6.67 0 3.34 3.34 0 0 1-6.67 0A3.34 3.34 0 0 1 2 9 M9 21v-6h6v6",
  down: "M6 9l6 6 6-6",
  right: "M9 6l6 6-6 6",
  left: "M15 6l-6 6 6 6",
  arrow: "M4 12h16m-6-6 6 6-6 6",
  up: "M5 17L18 4H7m11 0v11",
  fall: "M5 6l13 13H7m11 0V8",
  search: "M17 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0z M15 15l6 6",
  calendar: "M3 5h18v16H3z M3 10h18 M8 3v4 M16 3v4 M8 14h.5 M12 14h.5 M16 14h.5 M8 17h.5 M12 17h.5",
  download: "M12 3v12 M7 10l5 5 5-5 M4 15v5h16v-5",
  upload: "M12 15V3 M7 8l5-5 5 5 M4 15v5h16v-5",
  plus: "M12 4v16 M4 12h16",
  close: "M6 6l12 12 M18 6L6 18",
  dollar:
    "M21.5 12a9.5 9.5 0 1 1-19 0 9.5 9.5 0 0 1 19 0 M15 8h-5c-3 0-3 4 0 4h4c3 0 3 4 0 4H9 M12 6v12",
  wallet: "M19 8V4L5 6a2 2 0 0 0-2 2v10a2 2 0 0 0 2 2h16V8H3 M21 12h-6v4h6",
  bag: "M4 7h16l1 14H3z M8 10V6a4 4 0 1 1 8 0v4",
  warn: "M12 3L1.5 21h21z M12 10v4 M12 17h.1",
  info: "M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0 M12 11v5 M12 7h.1",
  clock: "M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0 M12 7v5l3 2",
  sync: "M3 10a9 9 0 0 1 16-4l2 3 M21 4v5h-5 M21 14a9 9 0 0 1-16 4l-2-3 M3 20v-5h5",
  bars: "M3 6h18 M3 12h18 M3 18h18",
  edit: "M4 15L16 3l5 5L9 20l-6 1z M13 6l5 5",
  exit: "M9 3H4v18h5 M10 12h12m-5-5 5 5-5 5",
  power: "M12 2v10 M6.5 5.8a9 9 0 1 0 11 0",
  check: "M4 12l5 5L20 6",
  percent: "M4 20L20 4 M7 4a3 3 0 1 0 .01 0 M17 14a3 3 0 1 0 .01 0",
  trend: "M2 6l8 8 4-4 8 8 M15 18h7v-7",
  pin: "M5 10a7 7 0 1 1 14 0q0 4-7 12-7-8-7-12 M10 10a2 2 0 1 0 4 0 2 2 0 1 0-4 0",
};
const icon = (k, w = 18) =>
  `<svg aria-hidden="true" width="${w}" height="${w}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="${marks[k]}"/></svg>`;
const logo =
  '<svg width="35" height="35" viewBox="0 0 40 40" aria-hidden="true"><rect width="40" height="40" rx="12" fill="#3867ff"/><path d="M10 27V12M30 28V13" stroke="white" stroke-width="5" stroke-linecap="round"/><path d="M6 25C16 26 20 14 34 15" fill="none" stroke="#75e6e9" stroke-width="4" stroke-linecap="round"/></svg>';
const drawings = {
  lamp: '<path fill="#42495a" d="M16 40h29l3 4H13z M25 41l-8-19 12-9 3 3-10 7 7 18z"/><circle cx="19" cy="23" r="3" fill="#aaa"/><path fill="#4a6984" d="M26 18C34-2 48 11 48 20l-2 8z"/><path fill="#f4cc80" d="M27 18q6 14 19 10z"/>',
  chair:
    '<path stroke="#454e5f" stroke-width="3" d="M12 18l33 28M46 18L12 46M9 23h16m9 0h16"/><path fill="#416566" d="M10 9h37l-4 25H15z"/><path fill="#6f9993" d="M13 11l15 5 17-5-4 14H17z"/><path fill="#243f42" d="M16 27l14 2 13-2v6H16z"/>',
  bottle:
    '<path fill="#5192a2" d="M17 12h21l-3 34H20z"/><path fill="#a8d0ce" d="M20 16h5l2 28h-4z"/><path fill="#254352" d="M16 9h23v5H16z M29 4h3v7h-3z"/><path fill="none" stroke="#518897" stroke-width="4" d="M37 18q18-4 0 17"/>',
  bag: '<rect x="23" y="6" width="10" height="10" rx="3" stroke="#493930" fill="none" stroke-width="2"/><rect x="12" y="10" width="32" height="37" rx="10" fill="#715343"/><rect x="15" y="11" width="26" height="34" rx="8" fill="#ad8261"/><rect x="17" y="28" width="22" height="15" rx="4" fill="#875d42"/><path fill="#f5d599" d="M25 17h7v5h-7z M19 31h18v1H19z"/>',
  headphones:
    '<path d="M11 34C3 2 53 2 45 34" stroke="#303647" stroke-width="5" fill="none"/><rect x="9" y="24" width="12" height="21" rx="6" fill="#5f6372"/><rect x="35" y="24" width="12" height="21" rx="6" fill="#394156"/>',
  pan: '<path d="M29 29L49 10" stroke="#775346" stroke-width="6" stroke-linecap="round"/><ellipse fill="#283647" cx="23" cy="34" rx="19" ry="12"/><ellipse fill="#778491" cx="23" cy="29" rx="19" ry="11"/><ellipse fill="#434a58" cx="23" cy="30" rx="15" ry="8"/>',
  plant:
    '<path fill="#337661" d="M27 29Q6 25 10 10Q27 12 27 27Q22 8 33 4Q40 20 30 27Q35 11 48 13Q46 30 27 29"/><path fill="#c9866a" d="M13 26h30l-5 20H18z"/><path fill="#ebad86" d="M11 24h34v6H11z"/>',
  box: '<path fill="#c19b72" d="M8 16h40v27H8z"/><path fill="#e9c9a7" d="M6 12h44v8H6z"/><path fill="#8a6543" d="M21 25h14v4H21z"/>',
};
function thumb(p) {
  return `<span class="thumb">${Object.hasOwn(drawings, p.icon) ? `<svg width="38" height="38" viewBox="0 0 56 56" aria-hidden="true"><ellipse fill="#132349" opacity=".09" cx="28" cy="46" rx="19" ry="3"/>${drawings[p.icon]}</svg>` : icon("cube", 21)}</span>`;
}
