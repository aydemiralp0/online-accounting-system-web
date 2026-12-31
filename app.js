"use strict";
const categoryTypes = { income: "Gelir", expense: "Gider" };
const storageKey = "hesap.transactions.v1";
const importDeclinedKey = "hesap.import-declined";
const reminderClosedKey = "hesap.recovery-reminder-closed";
const monthNames=["Ocak","Şubat","Mart","Nisan","Mayıs","Haziran","Temmuz","Ağustos","Eylül","Ekim","Kasım","Aralık"];
const $ = (id) => document.getElementById(id);
const currency = (cents, code = "TRY") => new Intl.NumberFormat("tr-TR", { style: "currency", currency: code }).format(cents / 100);
// Kur on binde bir ölçeğinde tam sayıdır: 325000 = 32,50 TL. Kural hesap/currency.py ile aynıdır.
const currencyName = (code) => code === "TRY" ? "TL" : code;
const rateText = (rate) => `${Math.trunc(rate / 10000)},${String(rate % 10000).padStart(4, "0").replace(/0{1,2}$/, "")}`;
function parseRate(text) { const match = /^(\d{1,5})(?:[.,](\d{1,4}))?$/.exec(text.trim()), rate = match ? Number(match[1]) * 10000 + Number((match[2] || "").padEnd(4, "0")) : 0; return rate <= 100000000 ? rate : 0; } // 0: geçersiz
const toTry = (cents, rate) => Number((BigInt(cents) * BigInt(rate) + 5000n) / 10000n); // yarım kuruş yukarı; çarpım 2^53'ü aşabilir
const rateError = (code) => `1 ${code} için geçerli bir kur girin (en fazla dört ondalık, ör. 32,50).`;
function showRateField(prefix, code) { // TL'de kur alanı gizli ve devre dışıdır
 const field = $(`${prefix}-rate`), hidden = code === "TRY"; $(`${prefix}-rate-field`).hidden = field.disabled = hidden; if (hidden) field.value = "";
 $(`${prefix}-rate-label`).textContent = `Kur (1 ${currencyName(code)} kaç TL?) *`;
}
function showTryHint(prefix, code, amountText) { // yazılan tutarın TL karşılığı
 const hint = $(`${prefix}-try`), amount = /^(\d{1,12})(?:\.(\d{1,2}))?$/.exec(amountText), rate = parseRate($(`${prefix}-rate`).value);
 hint.hidden = code === "TRY" || !amount || !rate; hint.textContent = hint.hidden ? "" : `TL karşılığı: ${currency(toTry(Number(amount[1]) * 100 + Number((amount[2] || "").padEnd(2, "0")), rate))}`;
}
const timeZone = "Europe/Istanbul";
const today = () => new Intl.DateTimeFormat("sv-SE", { timeZone, year: "numeric", month: "2-digit", day: "2-digit" }).format(new Date()); // sv-SE: YYYY-AA-GG
const validDate = (value) => typeof value === "string" && /^\d{4}-\d{2}-\d{2}$/.test(value) && !Number.isNaN(Date.parse(value)) && new Date(value).toISOString().slice(0,10) === value;
let categories = [], categoryRequest = null, activeCategory = null, customers = [], customersLoaded = false, editingId = null, editingCustomerId = null, deletingCustomer = null, activePaymentInvoice = null, activeRefundInvoice = null, editingInvoiceId = null, lastDashboard = null, toastTimer, announceTimer, currentRoute = null, dashboardRequest = null, reportRequest = null, customerRequest = null, companyRequest = null, companySave = null;
let openBusinessId = null, showAuthors = false, membersRequest = null; // sayfanın gösterdiği işletme; çerez bütün sekmelerde ortaktır
const pageSize = 50; // listelerde sayfa başına kayıt
const vatRates = [0, 1, 10, 20];
const quantityUnits = ["adet", "saat", "gün", "ay", "kg", "gram", "litre", "metre", "m²", "paket"]; // hesap/invoices.py ile aynı
const numberText = (value) => new Intl.NumberFormat("tr-TR").format(value);
const transactionFilters = { q:"search", type:"type-filter", category_id:"category-filter", month:"month-filter" }; // API parametresi: alan
const customerFilters = { q:"customer-search" };
const invoiceFilters = { q:"invoice-search", customer_id:"invoice-customer-filter", status:"invoice-status-filter", due_from:"invoice-due-from", due_to:"invoice-due-to" };
const themeButton = $("theme-toggle");
$("logout-button").addEventListener("click", async () => {
 if (!leaveSettings()) return;
 const button = $("logout-button"); button.disabled = true;
 try { await api("/api/auth/logout", { method: "POST" }); sessionStorage.removeItem(reminderClosedKey); location.href = "/giris"; }
 catch (error) { button.disabled = false; notify(error.message); }
});
function setTheme(theme) {
 document.documentElement.dataset.theme = theme;
 if (lastDashboard && currentRoute === "dashboard") drawDashboardCharts();
 const dark = theme === "dark";
 themeButton.querySelector("span").textContent = dark ? "☀️" : "🌙";
 themeButton.setAttribute("aria-label", dark ? "Açık temaya geç" : "Koyu temaya geç");
 themeButton.title = dark ? "Açık temaya geç" : "Koyu temaya geç";
}
setTheme(localStorage.getItem("hesap.theme") === "dark" ? "dark" : "light");
themeButton.addEventListener("click", () => {
 const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
 localStorage.setItem("hesap.theme", next); setTheme(next);
});

// Başka sekmede işletme değiştiyse sunucu bu sekmenin isteğini reddeder; kayıt yanlış işletmeye yazılmaz.
const businessHeader = () => openBusinessId ? { "X-Business-Id": String(openBusinessId) } : {};
async function api(path, options = {}) {
 const response = await fetch(path, { ...options, headers: { "Content-Type": "application/json", ...businessHeader(), ...(options.headers || {}) } }).catch(error => { throw error.name === "AbortError" ? error : new Error("Sunucuya ulaşılamadı."); });
 if (response.status === 401) { location.href = "/giris"; throw new Error("Oturum süreniz doldu."); }
 if (!response.ok) { const result = await response.json().catch(() => ({})); throw Object.assign(new Error(result.error || "Sunucu isteği tamamlanamadı."), { status: response.status }); }
 return response.status === 204 ? null : response.json();
}
// showModal() ile açılan pencere üst katmandadır ve dışındaki her şeyi etkisiz kılar. Bu yüzden bildirim en üstteki
// açık pencereye taşınır; ekran okuyucu metni ise sayfada ve her pencerede hazır duran duyuru alanlarına yazılır.
const dialogs = [...document.querySelectorAll("dialog")], openDialogs = [];
const topLayer = () => openDialogs.at(-1) || document.body;
for (const host of [document.body, ...dialogs]) { const region = document.createElement("div"); region.className = "sr-only announcer"; region.setAttribute("role", "status"); host.append(region); }
const dialogObserver = new MutationObserver(changes => {
 for (const { target } of changes) { const index = openDialogs.indexOf(target); if (index >= 0) openDialogs.splice(index, 1); if (target.open) openDialogs.push(target); }
 topLayer().append($("toast"));
});
for (const dialog of dialogs) dialogObserver.observe(dialog, { attributes: true, attributeFilter: ["open"] });
const clearAnnouncements = () => document.querySelectorAll(".announcer").forEach(region => region.textContent = "");
function notify(message) {
 clearTimeout(toastTimer); clearTimeout(announceTimer); clearAnnouncements(); $("toast").textContent = message; $("toast").hidden = false;
 toastTimer = setTimeout(() => { $("toast").hidden = true; clearAnnouncements(); }, 4500);
 announceTimer = setTimeout(() => topLayer().querySelector(":scope > .announcer").textContent = message, 150);
}
// Kategoriler sunucudan gelir. Seçim kutuları kategorinin numarasını tutar; ad başka yerde değişirse seçim kaybolmaz.
const categoriesOf = (type) => categories.filter(category => category.type === type);
const categoryById = (id) => categories.find(category => String(category.id) === String(id));
const categoryOption = (category) => new Option(category.name, String(category.id));
const defaultCategory = (type) => categoriesOf(type).find(category => type === "income" && category.name === "Hizmet geliri") || categoriesOf(type)[0];
function fillCategorySelect(select, list, selected) { // seçili kategori artık yoksa yerine başkası sessizce seçilmez
 const found = list.some(category => String(category.id) === String(selected));
 select.replaceChildren(...(found ? [] : [new Option("Kategori seçin", "")]), ...list.map(categoryOption)); select.value = found ? String(selected) : "";
}
function syncCategoryFilter() { // yalnızca seçili türün kategorileri kalır; türle çelişen seçim sıfırlanır
 const select = $("category-filter"), selected = select.value, type = $("type-filter").value;
 const groups = Object.entries(categoryTypes).filter(([key]) => !type || key === type).map(([key, label]) => { const group = document.createElement("optgroup"); group.label = label; group.append(...categoriesOf(key).map(categoryOption)); return group; });
 select.replaceChildren(new Option("Tüm kategoriler", ""), ...groups); select.value = selected; if (select.selectedIndex < 0) select.value = "";
}
function setCategories(list) {
 const filter = $("category-filter"), filtered = filter.value; categories = list; syncCategoryFilter();
 if (filter.value !== filtered && currentRoute === "transactions") lists.transactions.load({ announce: true }); // seçili kategori silinmiş
 if ($("transaction-dialog").open) fillCategorySelect($("category"), categoriesOf($("type").value), $("category").value);
 if ($("invoice-payment-dialog").open) fillCategorySelect($("invoice-payment-category"), categoriesOf("income"), $("invoice-payment-category").value);
 renderCategoryManager(); if ($("category-delete-dialog").open) showCategoryDelete();
}
async function loadCategories() {
 const request = new AbortController(); categoryRequest?.abort(); categoryRequest = request;
 try { const list = await api("/api/categories", { signal: request.signal }); if (request.signal.aborted) return false; setCategories(list); return true; }
 catch (error) { if (!request.signal.aborted) notify(`Kategoriler yüklenemedi: ${error.message}`); return false; }
}
// Kayıt sunucuda reddedildiyse kategori başka yerde silinmiş olabilir: seçenekler yenilenir, yazılanlar yerinde kalır.
async function recheckCategory(error, select) { if (error.status && await loadCategories() && !select.value) select.focus(); }
const updateTransactionTry = () => showTryHint("transaction", $("transaction-currency").value, $("amount").value);
function showTransactionCurrency() { const code = $("transaction-currency").value; $("transaction-amount-label").textContent = `Tutar (${currencyName(code)})`; showRateField("transaction", code); updateTransactionTry(); }
$("transaction-currency").addEventListener("change", showTransactionCurrency);
for (const id of ["amount", "transaction-rate"]) $(id).addEventListener("input", updateTransactionTry);
let transactionVisit = 0; // kayıt sürerken pencere kapatılıp yeniden açılırsa sonuç, sonradan açılan formu etkilemez
function setTransactionSaving(saving) { const button = $("transaction-form").querySelector("button[type=submit]"); button.disabled = saving; button.textContent = saving ? "Kaydediliyor…" : "İşlemi kaydet"; }
async function openForm(record = null, type = "income", title = "Yeni işlem ekle") {
 if (!await loadCategories()) return;
 transactionVisit++; setTransactionSaving(false); $("transaction-form").reset(); editingId = record?.id || null; $("dialog-title").textContent = record ? "İşlemi düzenle" : title; $("type").value = record?.type || type;
 const list = categoriesOf($("type").value); fillCategorySelect($("category"), list, (record ? list.find(category => category.name === record.category) : defaultCategory(type))?.id);
 $("transaction-currency").value = record?.currency || "TRY"; showTransactionCurrency(); if (record?.foreign_cents) $("transaction-rate").value = rateText(record.exchange_rate_e4);
 $("amount").value = record ? ((record.foreign_cents ?? record.cents) / 100).toFixed(2) : ""; updateTransactionTry(); $("date").value = record?.date || today(); $("description").value = record?.description || ""; $("form-error").textContent = ""; $("transaction-dialog").showModal();
}
function cell(text, className) { const td = document.createElement("td"); td.textContent = text; if (className) td.className = className; return td; }
// Dar ekranda satırlar CSS ile karta dönüşür; display değişince tablo anlamı kaybolmasın diye roller açıkça yazılır.
function prepareCardTable(table) {
 const labels = [...table.querySelectorAll("thead th")].map(th => th.textContent);
 for (const [selector, role] of [["thead,tbody", "rowgroup"], ["tr", "row"], ["th", "columnheader"], ["td", "cell"]]) table.querySelectorAll(selector).forEach(element => element.setAttribute("role", role));
 table.setAttribute("role", "table"); table.classList.add("card-table");
 for (const row of table.tBodies[0].rows) [...row.cells].forEach((td, index) => td.setAttribute("data-label", labels[index]));
}
// Gelir-gider, fatura ve müşteri listelerinin ortak davranışı: arama, filtre ve sayfalama sunucuda çalışır.
// Yanıt gelene kadar eldeki liste ekranda kalır. Yeni istek öncekini iptal eder; geç gelen eski yanıt yazılmaz.
function createList({ prefix, path, filters, syncFilters, unit, createRow, emptyText, noMatchText, errorTitle }) {
 const part=name=>$(prefix+name), wrap=part("table-wrap"), rows=part("rows"), empty=part("empty"), pager=part("pager"), status=part("filter-status");
 let page=1, pages=1, lastQuery="", timer=null, request=null;
 // Listenin ve CSV'nin filtreleri buradan çıkar; ikisi hep aynı kayıtları verir.
 function query() {
  const params=new URLSearchParams();
  for (const [name,id] of Object.entries(filters)) { const value=$(id).value.trim(); if (value) params.set(name,value); }
  const text=params.toString(); return text?`?${text}`:"";
 }
 function showEmpty([title,copy],button) {
  wrap.hidden=true; empty.hidden=false; part("empty-title").textContent=title; part("empty-copy").textContent=copy;
  for (const name of ["empty-add","retry"]) part(name).hidden=name!==button;
 }
 function showPage(items,total,filtered) {
  const first=(page-1)*pageSize+1, range=`${numberText(first)}–${numberText(first+items.length-1)}`;
  part("count").textContent=numberText(total); part("record-info").textContent=total?`${range} / ${numberText(total)} ${unit}`:`0 ${unit}`;
  rows.replaceChildren(...items.map(item=>{ const row=createRow(item); row.dataset.id=item.id; return row; })); prepareCardTable(rows.closest("table"));
  if (items.length) { wrap.hidden=false; empty.hidden=true; } else showEmpty(filtered?noMatchText:emptyText,filtered?"":"empty-add");
  pager.hidden=pages===1; part("previous").disabled=page===1; part("next").disabled=page===pages;
  return items.length?`${numberText(total)} ${unit} bulundu.${pages>1?` ${range} arası gösteriliyor, sayfa ${numberText(page)} / ${numberText(pages)}.`:""}`:part("empty-title").textContent;
 }
 function showError(error) { // eski satırlar güncelmiş gibi kalmasın
  part("count").textContent="–"; part("record-info").textContent=""; rows.replaceChildren(); pager.hidden=true; showEmpty([errorTitle,error.message],"retry");
  return `${errorTitle}: ${error.message}`;
 }
 // Odaktaki satır düğmesi yenilenir, sayfa düğmesi pasifleşir: odak aynı kaydın düğmesine, yoksa listenin başına geçer.
 function repaint(draw,toTop) {
  const focused=document.activeElement, row=rows.contains(focused)?focused.closest("tr"):null, index=row?[...row.querySelectorAll("button")].indexOf(focused):-1, paged=toTop&&(focused===document.body||pager.contains(focused));
  const message=draw(), list=wrap.hidden?empty:wrap, sameRow=row&&[...rows.rows].find(tr=>tr.dataset.id===row.dataset.id);
  if (paged||focused.disabled||!focused.getClientRects().length) (sameRow?.querySelectorAll("button")[index]||list).focus({preventScroll:true});
  if (toTop) list.scrollIntoView();
  return message;
 }
 async function load({announce=false,toTop=false}={}) {
  clearTimeout(timer); timer=null; request?.abort(); syncFilters?.();
  const current=new AbortController(), filter=query(), getPage=()=>api(`${path}${filter?`${filter}&`:"?"}limit=${pageSize}&page=${page}`,{signal:current.signal});
  request=current; status.textContent=""; if (filter!==lastQuery) page=1; lastQuery=filter;
  try {
   let data=await getPage(); if (current.signal.aborted) return;
   while (page>(pages=Math.max(1,Math.ceil(data.total/pageSize)))) { page=pages; announce=true; data=await getPage(); if (current.signal.aborted) return; } // son sayfa boşaldı
   const message=repaint(()=>showPage(data.items,data.total,filter!==""),toTop); if (announce) status.textContent=message;
  } catch (error) { if (current.signal.aborted) return; status.textContent=repaint(()=>showError(error),toTop); }
 }
 function turnPage(step) { page=Math.min(Math.max(page+step,1),pages); load({announce:true,toTop:true}); }
 part("previous").addEventListener("click",()=>turnPage(-1)); part("next").addEventListener("click",()=>turnPage(1));
 part("retry").addEventListener("click",()=>load({announce:true}));
 for (const id of Object.values(filters)) {
  if ($(id).matches("select")) $(id).addEventListener("change",()=>load({announce:true}));
  // Ay seçicisi olmayan tarayıcıda alan düz metindir; yarım yazılmış ay sunucuya gitmesin diye change beklenir.
  else $(id).addEventListener($(id).matches('[type="month"]')?"change":"input",()=>{ clearTimeout(timer); timer=setTimeout(()=>load({announce:true}),250); });
 }
 part("clear-filters")?.addEventListener("click",()=>{ for (const id of Object.values(filters)) $(id).value=""; load({announce:true}); });
 return { load, query, applyPendingFilter() { if (timer) load({announce:true}); } };
}
const lists = {
 transactions: createList({ prefix:"", path:"/api/transactions", filters:transactionFilters, syncFilters:syncCategoryFilter, unit:"kayıt", createRow:transactionRow, errorTitle:"İşlemler yüklenemedi",
  emptyText:["İlk kaydınızla başlayın","Bir gelir veya gider ekleyerek işletmenizin mali hareketlerini takip etmeye başlayın."], noMatchText:["Bu filtrelere uygun kayıt yok","Aramanızı veya filtreleri değiştirmeyi deneyin."] }),
 invoices: createList({ prefix:"invoice-", path:"/api/invoices", filters:invoiceFilters, unit:"fatura", createRow:invoiceRow, errorTitle:"Faturalar yüklenemedi",
  emptyText:["Henüz fatura yok","İlk faturayı oluşturarak müşteri ve hizmet kalemlerinizi kaydedin."], noMatchText:["Filtreye uygun fatura bulunamadı","Arama metnini veya filtreleri değiştirmeyi deneyin."] }),
 customers: createList({ prefix:"customer-", path:"/api/customers", filters:customerFilters, unit:"müşteri", createRow:customerRow, errorTitle:"Müşteriler yüklenemedi",
  emptyText:["Henüz müşteri yok","İlk müşterinizi ekleyerek müşteri listenizi oluşturmaya başlayın."], noMatchText:["Eşleşen müşteri bulunamadı","Arama sözcüğünü değiştirmeyi deneyin."] }),
};
// Kayıt değişince yalnızca açık ekran yenilenir; ötekiler zaten açılınca yeniden yüklenir.
const refreshView = () => currentRoute==="dashboard"?loadDashboard():lists[currentRoute]?.load();
function cellNote(text) { const note=document.createElement("small"); note.className="record-author"; note.textContent=text; return note; }
function authorLine(record) { // tek kişilik işletmede her satırda aynı ad yazmasın
 if (!showAuthors) return [];
 const names=[["Ekleyen",record.created_by],["Değiştiren",record.updated_by]].filter(([,name])=>name).map(([label,name])=>`${label}: ${name}`);
 return names.length?[cellNote(names.join(" · "))]:[];
}
function transactionRow(record) {
 const tr = document.createElement("tr"), isIncome = record.type === "income";
 const description=cell(record.description); description.append(...authorLine(record));
 tr.append(description,cell(record.category),cell(new Intl.DateTimeFormat("tr-TR").format(new Date(`${record.date}T12:00:00`))));
 const typeCell = cell(""), pill = document.createElement("span"); pill.className = `type-pill ${isIncome ? "income" : "expense"}`; pill.textContent = isIncome ? "↗ Gelir" : "↘ Gider"; typeCell.append(pill);
 const amount = cell(`${isIncome ? "+" : "−"}${currency(record.cents)}`,"amount-cell"); if (record.foreign_cents) amount.append(cellNote(`${currency(record.foreign_cents,record.currency)} · kur ${rateText(record.exchange_rate_e4)}`));
 tr.append(typeCell,amount);
 const actions = cell("");
 for (const [label,action] of (record.invoice_id ? [["Faturayı aç",()=>openInvoiceDetail(record.invoice_id)]] : [["Düzenle",()=>openForm(record)],["Sil",async()=>{ if (!confirm(`“${record.description}” kaydı silinsin mi?`)) return; try { await api(`/api/transactions/${record.id}`,{method:"DELETE"}); notify("İşlem silindi."); refreshView(); } catch(error) { notify(error.message); } }]]) ) {
  const button=document.createElement("button"); button.textContent=label; button.className=`row-action ${label==="Sil"?"delete":""} ${record.invoice_id?"":"can-edit"}`; button.setAttribute("aria-label",`${record.description}: ${label}`); button.addEventListener("click",action); actions.append(button);
 }
 tr.append(actions); return tr;
}
function showBusinessName(name) { $("business-name").textContent=name; $("business-avatar").textContent=Array.from(name)[0].toLocaleUpperCase("tr-TR"); }
async function loadProfile() {
 try {
  const me=await api("/api/auth/me"); showBusinessName((me.business_name||"").trim()||"İşletmem"); openBusinessId=me.business_id; showRole(me.role);
  if (me.is_shared!==showAuthors) { showAuthors=me.is_shared; lists[currentRoute]?.load(); }
  $("business-switch").replaceChildren(...me.businesses.map(business=>new Option(business.name,String(business.id)))); $("business-switch").value=String(me.business_id); $("business-switch-field").hidden=me.businesses.length<2;
  $("password-username").defaultValue=$("recovery-username").defaultValue=me.username; // şifre yöneticisi hesabı tanısın; reset() bu değeri silmez
  setRecoveryState(me.has_recovery_code); $("recovery-reminder").hidden=me.has_recovery_code!==false||sessionStorage.getItem(reminderClosedKey)===me.username;
 } catch (error) { showBusinessName("İşletmem"); }
}
function setRecoveryState(hasCode) {
 $("recovery-warning").hidden=!hasCode; $("recovery-open").textContent=hasCode?"Kodu yenile":"Kod oluştur"; $("recovery-dialog-title").textContent=hasCode?"Kurtarma kodunu yenile":"Kurtarma kodu oluştur";
 $("recovery-section-copy").textContent=hasCode?"Şifre değiştirmek kurtarma kodunuzu geçersiz kılmaz. Şifrenizi başkasının bildiğini düşünüyorsanız kodu da yenileyin.":"Şifrenizi unutursanız hesabınıza bu kodla dönersiniz.";
}
$("recovery-reminder-close").addEventListener("click",()=>{ sessionStorage.setItem(reminderClosedKey,$("password-username").defaultValue); $("recovery-reminder").hidden=true; $("password-button").focus(); });
function legacyRecords() {
 try { const saved=JSON.parse(localStorage.getItem(storageKey)); return Array.isArray(saved)?saved:[]; } catch (error) { return []; }
}
async function offerLegacyImport() {
 const legacy=legacyRecords(); if (!legacy.length) return;
 try {
  // Kayıtların kime ait olduğu bilinmez: onay yoksa aktarılmaz, silinmez ve bu hesaba aynı oturumda yeniden sorulmaz.
  const me=await api("/api/auth/me"); if (me.role==="viewer"||sessionStorage.getItem(importDeclinedKey)===me.username) return;
  if ((await api("/api/transactions?limit=1&page=1")).total>0) return;
  if (!confirm(`Bu tarayıcıda eski sürümden kalan ${legacy.length} kayıt bulundu.\nKayıtlar “${me.business_name}” hesabına aktarılsın mı?\nVazgeçerseniz kayıtlar tarayıcıda kalır.`)) { sessionStorage.setItem(importDeclinedKey,me.username); return; }
  await api("/api/transactions/import",{method:"POST",body:JSON.stringify(legacy)});
  localStorage.removeItem(storageKey); notify(`${legacy.length} eski kayıt hesabınıza aktarıldı.`);
  if(currentRoute==="dashboard"||currentRoute==="transactions")refreshView();
 } catch (error) { notify(`Eski kayıtlar aktarılamadı: ${error.message}`); }
}
$("transaction-form").addEventListener("submit", async event => {
 event.preventDefault(); const amount=$("amount").value, description=$("description").value.trim(), cents=Math.round(Number(amount)*100);
 if (!description || !/^\d+(?:\.\d{1,2})?$/.test(amount) || !Number.isSafeInteger(cents) || cents<=0 || cents>99999999999 || !validDate($("date").value)) { $("form-error").textContent="Geçerli açıklama, tarih ve en fazla iki ondalık basamaklı pozitif tutar girin."; return; }
 const code=$("transaction-currency").value, rate=parseRate($("transaction-rate").value);
 if (code!=="TRY"&&!rate) { $("form-error").textContent=rateError(code); $("transaction-rate").focus(); return; }
 const record={type:$("type").value,currency:code,...(code==="TRY"?{cents}:{foreign_cents:cents,exchange_rate_e4:rate}),date:$("date").value,category:categoryById($("category").value)?.name,description};
 const id=editingId, visit=transactionVisit, waiting=()=>visit===transactionVisit&&$("transaction-dialog").open; $("form-error").textContent=""; setTransactionSaving(true);
 try {
  await api(id?`/api/transactions/${id}`:"/api/transactions",{method:id?"PUT":"POST",body:JSON.stringify(record)});
  if (waiting()) $("transaction-dialog").close(); notify(id?"İşlem güncellendi.":"İşlem kaydedildi."); refreshView();
 } catch(error) {
  if (waiting()) { $("form-error").textContent=error.message; recheckCategory(error,$("category")); } else notify(`İşlem kaydedilemedi: ${error.message}`);
 } finally { if (visit===transactionVisit) setTransactionSaving(false); }
});
$("type").addEventListener("change",()=>fillCategorySelect($("category"),categoriesOf($("type").value),defaultCategory($("type").value)?.id));
for (const id of ["add-button","empty-add"]) $(id).addEventListener("click",()=>openForm());
for (const id of ["close-dialog","cancel-dialog"]) $(id).addEventListener("click",()=>$ ("transaction-dialog").close());

// Ad, adres ve vergi bilgileri işletme ve müşteri formunda ortaktır. Alanın kimliği önek + API adıdır: company-tax-office ↔ tax_office.
const companyKeys=["name","address","tax_office","tax_number","invoice_prefix"], customerKeys=["name","email","phone","address","tax_office","tax_number"];
const detailField=(prefix,key)=>$(`${prefix}-${key.replace("_","-")}`);
function setFieldError(field,message) {
 $(`${field.id}-error`).textContent=message;
 if (message) field.setAttribute("aria-invalid","true"); else field.removeAttribute("aria-invalid");
}
function fillDetails(prefix,keys,record) { // defaultValue kayıtlı değeri tutar; kaydedilmemiş değişiklik onunla bulunur
 $(`${prefix}-form-error`).textContent="";
 for (const key of keys) { const field=detailField(prefix,key); field.value=record?.[key]||""; field.defaultValue=field.value; setFieldError(field,""); }
}
function readDetails(prefix,keys) { // hata varsa alanında gösterilir, odak ilk hatalı alana gider ve null döner
 const data=Object.fromEntries(keys.map(key=>[key,detailField(prefix,key).value.trim()])); data.tax_number=data.tax_number.replace(/\s/g,"");
 const errors={
  name:data.name?"":prefix==="company"?"İşletme adını girin.":"Ad soyad veya ünvan alanı zorunludur.",
  address:data.address.split("\n").length>5?"Adres en çok 5 satır olabilir.":"",
  tax_number:!data.tax_number||/^[0-9]{10,11}$/.test(data.tax_number)?"":"Vergi numarası 10, T.C. kimlik numarası 11 rakamdan oluşmalı.",
  invoice_prefix:/^[A-Za-z0-9ÇĞİÖŞÜçğıöşü]{1,10}$/.test(data.invoice_prefix)?"":"Fatura ön eki 1–10 harf veya rakamdan oluşmalı.",
 };
 $(`${prefix}-form-error`).textContent=""; for (const key of keys) setFieldError(detailField(prefix,key),errors[key]||"");
 const wrong=keys.find(key=>errors[key]); if (!wrong) return data;
 detailField(prefix,wrong).focus(); return null;
}
// Sunucu hatası alan adı taşımaz: ileti bir alandan söz ediyorsa o alanda, etmiyorsa formun altında gösterilir.
const detailErrorWords=[["invoice_prefix",/ön eki/],["email",/e-posta/i],["phone",/telefon/i],["tax_office",/vergi dairesi/i],["tax_number",/vergi|kimlik/i],["address",/adres/i],["name",/adı/]];
function showDetailsError(prefix,keys,error) {
 const key=error.status===400?detailErrorWords.find(([,words])=>words.test(error.message))?.[0]:null;
 if (keys.includes(key)) { setFieldError(detailField(prefix,key),error.message); detailField(prefix,key).focus(); } else $(`${prefix}-form-error`).textContent=error.message;
}
for (const [prefix,keys] of [["company",companyKeys],["customer",customerKeys]]) for (const key of keys) detailField(prefix,key).addEventListener("input",event=>setFieldError(event.currentTarget,""));

// İşletme Ayarları. Sayfaya eklenen her bölümün input ve textarea alanları kaydedilmemiş değişiklik uyarısına kendiliğinden girer.
const settingsDirty=()=>[...$("view-settings").querySelectorAll("input,textarea")].some(field=>field.value!==field.defaultValue);
function leaveSettings() { // kullanıcı kalmak isterse false
 if (!settingsDirty()) return true;
 if (!confirm("Kaydetmediğiniz değişiklikler var.\nSayfadan ayrılırsanız bu değişiklikler kaybolur. Ayrılmak istiyor musunuz?")) return false;
 $("view-settings").querySelectorAll("form").forEach(form=>form.reset()); return true;
}
window.addEventListener("beforeunload",event=>{ if (settingsDirty()) warnBeforeLeaving(event); });
async function loadCompany() { // form yalnızca kayıtlı bilgiler gelince görünür; boş form kaydedilip bilgiler silinemez
 const request=new AbortController(), feedback=$("company-feedback"); companyRequest?.abort(); companyRequest=request;
 $("company-form").hidden=true; feedback.hidden=false; feedback.className="dashboard-feedback is-loading"; $("company-feedback-text").textContent="İşletme bilgileri yükleniyor…"; $("company-retry").hidden=true;
 try {
  await companySave; const company=await api("/api/business",{signal:request.signal}); if (request.signal.aborted) return; // yoldaki kayıt bitmeden okunan bilgi eski olurdu
  fillDetails("company",companyKeys,company); $("company-form").hidden=false; feedback.hidden=true;
 } catch (error) {
  if (request.signal.aborted) return;
  feedback.className="dashboard-feedback is-error"; $("company-feedback-text").textContent=`İşletme bilgileri yüklenemedi: ${error.message}`; $("company-retry").hidden=false;
 }
}
$("company-retry").addEventListener("click",async()=>{ await loadCompany(); if (document.activeElement===document.body) ($("company-form").hidden?$("company-retry"):$("company-name")).focus(); });
$("company-form").addEventListener("submit",async event=>{
 event.preventDefault(); const button=$("company-save"); if (button.disabled) return;
 const data=readDetails("company",companyKeys); if (!data) return;
 const setBusy=busy=>{ button.disabled=busy; button.textContent=busy?"Kaydediliyor…":"Değişiklikleri kaydet"; for (const key of companyKeys) detailField("company",key).readOnly=busy; };
 let saved,failure; setBusy(true);
 companySave=api("/api/business",{method:"PUT",body:JSON.stringify(data)}).then(result=>{ saved=result; },error=>{ failure=error; }); await companySave;
 setBusy(false); if (currentRoute==="settings"&&document.activeElement===document.body) button.focus();
 if (saved) { fillDetails("company",companyKeys,saved); showBusinessName(saved.name); notify("İşletme bilgileri kaydedildi."); }
 else if (currentRoute==="settings") showDetailsError("company",companyKeys,failure); else notify(`İşletme bilgileri kaydedilemedi: ${failure.message}`);
});

// Üyeler, davetler ve işletme değiştirme. Yetkiyi sunucu denetler; burada yalnızca işe yaramayacak düğmeler gizlenir.
const roleNames={admin:"Yönetici",editor:"Düzenleyici",viewer:"Salt okunur"};
function showRole(role) { document.body.dataset.role=role; for (const key of companyKeys) detailField("company",key).readOnly=role!=="admin"; }
function reloadPage() { history.replaceState(null,"",`${location.pathname}#dashboard`); location.reload(); } // eski işletmenin hiçbir verisi ekranda kalmasın; hash atamak sayfayı yenilenmeden önce bir kez daha yüklerdi
function memberItem(title,...parts) {
 const item=document.createElement("li"), info=document.createElement("div"), name=document.createElement("strong"), actions=document.createElement("div");
 name.textContent=title; info.append(name); actions.className="category-actions"; actions.append(...parts); item.append(info,actions); return [item,info];
}
function smallText(text) { const small=document.createElement("small"); small.textContent=text; return small; }
function rowButton(text,label,handler) { const button=document.createElement("button"); button.type="button"; button.className="row-action delete"; button.textContent=text; button.setAttribute("aria-label",label); button.addEventListener("click",handler); return button; }
function memberRow(member,isAdmin) {
 const title=`${member.username}${member.is_self?" (siz)":""}`;
 if (!isAdmin) { const [item,info]=memberItem(title); info.append(smallText(roleNames[member.role])); return item; }
 const select=document.createElement("select"); select.setAttribute("aria-label",`${member.username} rolü`); select.autocomplete="off";
 select.append(...Object.entries(roleNames).map(([role,name])=>new Option(name,role))); select.value=member.role;
 select.addEventListener("change",()=>changeMembers(()=>api(`/api/members/${member.user_id}`,{method:"PUT",body:JSON.stringify({role:select.value})}),`${member.username} rolü`));
 const remove=rowButton("Çıkar",`${member.username}: Çıkar`,()=>{ if (confirm(`“${member.username}” işletmeden çıkarılsın mı?\nEklediği kayıtlar kalır.`)) changeMembers(()=>api(`/api/members/${member.user_id}`,{method:"DELETE"})); });
 return memberItem(title,select,...(member.is_self?[]:[remove]))[0];
}
function inviteRow(invite) {
 const until=formatTimestamp(invite.expires_at), cancel=rowButton("İptal et",`Daveti iptal et: ${roleNames[invite.role]}, ${until}`,()=>{ if (confirm("Bu davet iptal edilsin mi?\nKod artık kullanılamaz.")) changeMembers(()=>api(`/api/invites/${invite.id}`,{method:"DELETE"})); });
 const [item,info]=memberItem(roleNames[invite.role],cancel); info.append(smallText(`${until} tarihine kadar geçerli${invite.created_by?` · Oluşturan: ${invite.created_by}`:""}`)); return item;
}
async function loadMembers() {
 const request=new AbortController(); membersRequest?.abort(); membersRequest=request; $("members-error").textContent="";
 try {
  const members=await api("/api/members",{signal:request.signal}), own=members.find(member=>member.is_self), isAdmin=own.role==="admin";
  const invites=isAdmin?await api("/api/invites",{signal:request.signal}):[]; if (request.signal.aborted) return;
  showRole(own.role); $("member-list").replaceChildren(...members.map(member=>memberRow(member,isAdmin))); $("invite-list").replaceChildren(...invites.map(inviteRow));
 } catch (error) { if (!request.signal.aborted) $("members-error").textContent=`Üyeler yüklenemedi: ${error.message}`; }
}
async function changeMembers(send,label) { // liste her durumda yenilenir; reddedilen rol değişikliği ekranda kalmaz
 let failure; try { notify((await send()).message); } catch (error) { failure=error; }
 $("invite-result").hidden=true; await loadMembers(); if (failure) $("members-error").textContent=failure.message;
 if (document.activeElement===document.body) ([...$("member-list").querySelectorAll("select")].find(select=>select.getAttribute("aria-label")===label)||$("member-list")).focus();
}
$("invite-form").addEventListener("submit",async event=>{
 event.preventDefault(); const button=$("invite-create"); if (button.disabled) return; button.disabled=true;
 try { const invite=await api("/api/invites",{method:"POST",body:JSON.stringify({role:$("invite-role").value})}); await loadMembers(); $("invite-code").textContent=invite.code; $("invite-result").hidden=false; }
 catch (error) { $("members-error").textContent=error.message; }
 finally { button.disabled=false; }
});
$("invite-copy").addEventListener("click",async()=>{
 try { await navigator.clipboard.writeText($("invite-code").textContent); notify("Kod kopyalandı."); }
 catch (error) { getSelection().selectAllChildren($("invite-code")); notify("Kod kopyalanamadı. Seçili kodu elle kopyalayın."); }
});
$("leave-business").addEventListener("click",async()=>{
 if (!confirm(`“${$("business-name").textContent}” işletmesinden ayrılmak istiyor musunuz?\nYeniden katılmak için yeni bir davet gerekir. Eklediğiniz kayıtlar kalır.`)) return;
 try { await api("/api/members/me",{method:"DELETE"}); reloadPage(); } catch (error) { $("members-error").textContent=error.message; }
});
$("join-form").addEventListener("submit",async event=>{
 event.preventDefault(); const field=$("join-code"), button=$("join-button"); if (button.disabled) return; $("join-error").textContent="";
 if (field.value.replace(/[\s-]/g,"").length!==16) { $("join-error").textContent="Davet kodu 16 harf ve rakamdan oluşur."; field.focus(); return; }
 button.disabled=true;
 try { await api("/api/businesses/join",{method:"POST",body:JSON.stringify({code:field.value})}); $("join-form").reset(); reloadPage(); }
 catch (error) { $("join-error").textContent=error.message; field.focus(); }
 finally { button.disabled=false; }
});
$("business-switch").addEventListener("change",async event=>{
 const select=event.currentTarget, back=()=>{ select.value=String(openBusinessId); }; if (!leaveSettings()) { back(); return; }
 try { await api("/api/businesses/switch",{method:"POST",body:JSON.stringify({business_id:Number(select.value)})}); reloadPage(); }
 catch (error) { back(); notify(error.message); }
});

const pages = {
 dashboard: { title:"Özet Paneli", eyebrow:"GENEL BAKIŞ", subtitle:"İşletmenizin mali durumunu tek ekranda görüntüleyin." },
 transactions: { title:"Gelir-Giderler", eyebrow:"MALİ HAREKETLER", subtitle:"İşletmenizin gelir ve gider kayıtlarını yönetin." },
 invoices: { title:"Faturalar", eyebrow:"SATIŞ VE TAHSİLAT", subtitle:"Fatura ve tahsilat işlemlerinizi takip edin." },
 customers: { title:"Müşteriler", eyebrow:"MÜŞTERİ YÖNETİMİ", subtitle:"Müşteri bilgilerinizi tek yerde düzenleyin." },
 reports: { title:"Raporlar", eyebrow:"DÖNEM RAPORLARI", subtitle:"Seçtiğiniz tarih aralığının özetini görün ve dosya olarak indirin." },
 settings: { title:"İşletme Ayarları", eyebrow:"AYARLAR", subtitle:"İşletmenizin bilgilerini ve üyelerini yönetin." },
};
const sidebar = $("sidebar"), sidebarToggle = $("sidebar-toggle"), sidebarBackdrop = $("sidebar-backdrop");
function closeSidebar() { sidebar.classList.remove("open"); document.body.classList.remove("sidebar-open"); sidebarBackdrop.hidden=true; sidebarToggle.setAttribute("aria-expanded","false"); sidebarToggle.setAttribute("aria-label","Menüyü aç"); }
function openSidebar() { sidebar.classList.add("open"); document.body.classList.add("sidebar-open"); sidebarBackdrop.hidden=false; sidebarToggle.setAttribute("aria-expanded","true"); sidebarToggle.setAttribute("aria-label","Menüyü kapat"); }
function renderRoute() {
 let route=location.hash.slice(1);
 if (!pages[route]) { route="dashboard"; history.replaceState(null,"",`${location.pathname}${location.search}#${route}`); }
 if (currentRoute==="settings"&&route!=="settings"&&!leaveSettings()) { history.replaceState(null,"",`${location.pathname}${location.search}#settings`); return; }
 const page=pages[route];
 document.querySelectorAll("[data-view]").forEach(view=>{view.hidden=view.dataset.view!==route;});
 document.querySelectorAll("[data-route]").forEach(link=>{const active=link.dataset.route===route;link.classList.toggle("active",active);if(active)link.setAttribute("aria-current","page");else link.removeAttribute("aria-current");});
 $("breadcrumb-current").textContent=page.title; $("page-title").textContent=page.title; $("page-eyebrow").textContent=page.eyebrow; $("page-subtitle").textContent=page.subtitle;
 $("add-button").hidden=route!=="transactions"; document.title=`${page.title} — Hesap`;
 if(route==="dashboard"&&currentRoute!=="dashboard")loadDashboard();
 if(lists[route]&&currentRoute!==route)lists[route].load();
 if(route==="invoices"&&currentRoute!=="invoices")loadCustomerOptions();
 if(route==="reports"&&currentRoute!=="reports")loadReport();
 if(route==="settings"&&currentRoute!=="settings"){loadCompany();loadMembers();}
 if(route==="transactions"&&currentRoute!=="transactions")loadCategories();
 currentRoute=route;
 closeSidebar();
}
sidebarToggle.addEventListener("click",()=>sidebar.classList.contains("open")?closeSidebar():openSidebar());
sidebarBackdrop.addEventListener("click",closeSidebar);
document.querySelectorAll("[data-route]").forEach(link=>link.addEventListener("click",closeSidebar));
document.addEventListener("keydown",event=>{if(event.key==="Escape")closeSidebar();});
window.addEventListener("hashchange",renderRoute);
setupDashboardFilters();
$("dashboard-month").addEventListener("change",loadDashboard); $("dashboard-year").addEventListener("change",loadDashboard);
$("dashboard-retry").addEventListener("click",retryDashboard);
$("quick-income").addEventListener("click",()=>openForm(null,"income","Yeni gelir ekle"));
$("quick-expense").addEventListener("click",()=>openForm(null,"expense","Yeni gider ekle"));
$("quick-invoice").addEventListener("click",()=>{location.hash="invoices";});
// Özet kartları bağlantıdır: tıklanınca önce filtreler yazılır, sonra bağlantı sayfayı açar ve liste bir kez yüklenir.
function presetFilters(filters,values){for(const [name,id] of Object.entries(filters))$(id).value=values[name]||"";}
const dashboardMonth=()=>`${$("dashboard-year").value}-${$("dashboard-month").value.padStart(2,"0")}`;
for(const [card,type] of [["card-income","income"],["card-expense","expense"],["card-net",""]])$(card).addEventListener("click",()=>presetFilters(transactionFilters,{type,month:dashboardMonth()}));
$("card-pending").addEventListener("click",()=>presetFilters(invoiceFilters,{status:"open"}));
$("dashboard-reports-button").addEventListener("click",()=>{setReportMonths(dashboardMonth());location.hash="reports";});
setupReports();
if(!location.hash)history.replaceState(null,"",`${location.pathname}${location.search}#dashboard`);
renderRoute();
offerLegacyImport();
loadProfile();

function customerRow(customer) {
 const row=document.createElement("tr");
 const name=cell(customer.name,"customer-name-cell"); name.append(...authorLine(customer));
 const email=cell(customer.email||"—");
 const phone=cell(customer.phone||"—");
 const added=cell(formatTimestamp(customer.created_at));
 const actions=cell(""); actions.className="customer-actions-cell";
 for(const [label,handler] of [["Düzenle",()=>openCustomerDialog(customer)],["Sil",()=>openCustomerDeleteDialog(customer)]]){
  const button=document.createElement("button"); button.type="button"; button.textContent=label; button.className=`row-action can-edit ${label==="Sil"?"delete":""}`; button.setAttribute("aria-label",`${customer.name}: ${label}`); button.addEventListener("click",handler); actions.append(button);
 }
 row.append(name,email,phone,added,actions); return row;
}

// Seçim kutuları (fatura formu ve fatura filtresi) bütün müşterileri ister; müşteri ekranındaki liste ise sayfa sayfa gelir.
function setCustomers(list) {
 customers=list;
 const filter=$("invoice-customer-filter"),selected=filter.value;
 filter.replaceChildren(new Option("Tüm müşteriler",""),...customers.map(customer=>new Option(customer.name,String(customer.id))));
 filter.value=customers.some(customer=>String(customer.id)===selected)?selected:"";
 if(filter.value!==selected&&currentRoute==="invoices")lists.invoices.load(); // seçili müşteri silinmiş
}
async function loadCustomerOptions() {
 const request=new AbortController(); customerRequest?.abort(); customerRequest=request; customersLoaded=false;
 try { const list=await api("/api/customers/options",{signal:request.signal}); if(request.signal.aborted)return; setCustomers(list); customersLoaded=true; }
 catch(error) { if(!request.signal.aborted)notify(`Müşteri seçenekleri yüklenemedi: ${error.message}`); }
}

function openCustomerDialog(customer=null) {
 fillDetails("customer",customerKeys,customer); editingCustomerId=customer?.id||null;
 $("customer-dialog-title").textContent=customer?"Müşteriyi düzenle":"Yeni müşteri ekle";
 $("customer-save-button").textContent=customer?"Değişiklikleri kaydet":"Müşteriyi kaydet";
 $("customer-dialog").showModal(); $("customer-name").focus();
}

function openCustomerDeleteDialog(customer) {
 deletingCustomer=customer; $("customer-delete-copy").textContent=`“${customer.name}” müşterisini silmek istediğinize emin misiniz? Bu müşteriye bağlı faturası varsa silme işlemi yapılmaz.`;
 $("customer-delete-error").textContent=""; $("customer-delete-dialog").showModal();
}

for(const id of ["customer-add-button","customer-empty-add"])$(id).addEventListener("click",()=>openCustomerDialog());
for(const id of ["customer-close-dialog","customer-cancel-dialog"])$(id).addEventListener("click",()=>$("customer-dialog").close());
$("customer-form").addEventListener("submit",async event=>{
 event.preventDefault(); const payload=readDetails("customer",customerKeys); if(!payload)return;
 const button=$("customer-save-button"); button.disabled=true; button.textContent="Kaydediliyor…";
 try{
  await api(editingCustomerId?`/api/customers/${editingCustomerId}`:"/api/customers",{method:editingCustomerId?"PUT":"POST",body:JSON.stringify(payload)});
  $("customer-dialog").close(); notify(editingCustomerId?"Müşteri güncellendi.":"Müşteri eklendi."); refreshView(); loadCustomerOptions();
 }catch(error){showDetailsError("customer",customerKeys,error);}
 finally{button.disabled=false;button.textContent=editingCustomerId?"Değişiklikleri kaydet":"Müşteriyi kaydet";}
});
$("customer-delete-close").addEventListener("click",()=>$("customer-delete-dialog").close());
$("customer-delete-cancel").addEventListener("click",()=>$("customer-delete-dialog").close());
$("customer-delete-confirm").addEventListener("click",async()=>{
 if(!deletingCustomer)return; const button=$("customer-delete-confirm"); button.disabled=true; button.textContent="Siliniyor…"; $("customer-delete-error").textContent="";
 try{await api(`/api/customers/${deletingCustomer.id}`,{method:"DELETE"});$("customer-delete-dialog").close();notify("Müşteri silindi.");deletingCustomer=null;refreshView();loadCustomerOptions();}
 catch(error){$("customer-delete-error").textContent=error.message;}
 finally{button.disabled=false;button.textContent="Evet, sil";}
});

function formatDate(value){return value?new Intl.DateTimeFormat("tr-TR").format(new Date(`${value.slice(0,10)}T12:00:00`)):"—";}
// created_at sunucudan UTC gelir ("YYYY-MM-DD HH:MM:SS"); Türkiye tarihine çevrilir. Saatsiz tarihler formatDate ile kaydırılmadan yazılır.
function formatTimestamp(value){return value?new Intl.DateTimeFormat("tr-TR",{timeZone}).format(new Date(`${value.replace(" ","T")}Z`)):"—";}
function invoiceStatusLabel(status){return({unpaid:"Ödenmedi",partially_paid:"Kısmi ödendi",paid:"Ödendi",cancelled:"İptal"})[status]||status;}
function invoiceStatusClass(status){return({unpaid:"unpaid",partially_paid:"partial",paid:"paid",cancelled:"cancelled",overdue:"overdue"})[status]||"";}
function invoiceDisplayStatus(invoice){return invoice.is_overdue?"overdue":invoice.status;}
function invoiceDisplayStatusLabel(invoice){return `${invoice.is_overdue?"Gecikmiş":invoiceStatusLabel(invoice.status)}${invoice.refunded_cents?invoice.refunded_cents>=invoice.paid_cents?" · iade edildi":" · kısmi iade":""}`;}
function invoiceRow(invoice){
 const row=document.createElement("tr");
 if(invoice.is_overdue)row.classList.add("invoice-overdue-row");
 row.append(cell(invoice.invoice_number,"invoice-number-cell"),cell(invoice.customer_name),cell(formatDate(invoice.due_date)),cell(currency(invoice.total_cents,invoice.currency),"amount-cell"),cell(currency(invoice.remaining_cents,invoice.currency),"amount-cell"));
 const statusCell=cell(""); const badge=document.createElement("span"); badge.className=`invoice-status ${invoiceStatusClass(invoiceDisplayStatus(invoice))}`; badge.textContent=invoiceDisplayStatusLabel(invoice); statusCell.append(badge); row.append(statusCell);
 const actionCell=cell(""); actionCell.className="invoice-actions-cell"; const detailButton=document.createElement("button"); detailButton.type="button"; detailButton.className="row-action"; detailButton.textContent="Detay"; detailButton.setAttribute("aria-label",`${invoice.invoice_number} faturasının detayını görüntüle`); detailButton.addEventListener("click",()=>openInvoiceDetail(invoice.id)); actionCell.append(detailButton);
 if(invoice.remaining_cents>0&&invoice.status!=="cancelled"){const paymentButton=document.createElement("button");paymentButton.type="button";paymentButton.className="row-action payment-action can-edit";paymentButton.textContent="Tahsilat Ekle";paymentButton.setAttribute("aria-label",`${invoice.invoice_number} için tahsilat ekle`);paymentButton.addEventListener("click",()=>openInvoicePayment(invoice));actionCell.append(paymentButton);}
 row.append(actionCell);
 return row;
}
function quantityText(milli){const rest=milli%1000;return `${(milli-rest)/1000}${rest?`,${String(rest).padStart(3,"0").replace(/0+$/,"")}`:""}`;} // binde bir: 1500 -> 1,5
const invoiceCurrency=()=>$("invoice-currency").value, priceText=()=>`Birim fiyat (${currencyName(invoiceCurrency())})`;
function showInvoiceCurrency(){showRateField("invoice",invoiceCurrency());$("invoice-items").querySelectorAll(".invoice-price-name").forEach(name=>{name.textContent=priceText();});updateInvoiceTotals();}
$("invoice-currency").addEventListener("change",showInvoiceCurrency);$("invoice-rate").addEventListener("input",()=>updateInvoiceTotals());
function addInvoiceItem(item={}){ // yeni kalem, son kalemin KDV oranıyla gelir
 const vatRate=item.vat_rate??Number($("invoice-items").querySelector(".invoice-item-row:last-child .invoice-item-vat")?.value||0);
 const row=document.createElement("div"); row.className="invoice-item-row"; row.setAttribute("role","group");
 const descLabel=document.createElement("label"); descLabel.textContent="Açıklama";
 const description=document.createElement("input"); description.className="invoice-item-description"; description.type="text"; description.maxLength=200; description.placeholder="Ürün veya hizmet"; description.value=item.description||""; description.required=true; descLabel.append(description);
 const qtyLabel=document.createElement("label"); qtyLabel.textContent="Miktar";
 const quantity=document.createElement("input"); quantity.className="invoice-item-quantity"; quantity.type="text"; quantity.inputMode="decimal"; quantity.autocomplete="off"; quantity.maxLength=10; quantity.pattern="\\d{1,6}([.,]\\d{1,3})?"; quantity.title="En çok üç ondalık basamak, ör. 1,5"; quantity.value=quantityText(item.quantity_milli||1000); quantity.required=true; qtyLabel.append(quantity);
 const unitLabel=document.createElement("label"); unitLabel.textContent="Birim";
 const unit=document.createElement("select"); unit.className="invoice-item-unit"; unit.append(...quantityUnits.map(name=>new Option(name,name))); unit.value=item.unit||"adet"; unitLabel.append(unit);
 const priceLabel=document.createElement("label"), priceName=document.createElement("span"); priceName.className="invoice-price-name"; priceName.textContent=priceText(); priceLabel.append(priceName);
 const price=document.createElement("input"); price.className="invoice-item-price"; price.type="number"; price.min="0.01"; price.max="999999999.99"; price.step="0.01"; price.placeholder="0,00"; price.value=item.unit_amount_cents?(item.unit_amount_cents/100).toFixed(2):""; price.required=true; priceLabel.append(price);
 const vatLabel=document.createElement("label"); vatLabel.textContent="KDV oranı";
 const vat=document.createElement("select"); vat.className="invoice-item-vat"; vat.append(...vatRates.map(rate=>new Option(`%${rate}`,String(rate)))); vat.value=String(vatRate); vatLabel.append(vat);
 const sumBox=document.createElement("div"); sumBox.className="invoice-item-sum"; sumBox.innerHTML="<span>Satır toplamı</span><strong>₺0,00</strong>";
 const remove=document.createElement("button"); remove.type="button"; remove.className="remove-invoice-item"; remove.textContent="Sil"; remove.setAttribute("aria-label","Bu fatura kalemini kaldır");
 row.append(descLabel,qtyLabel,unitLabel,priceLabel,vatLabel,sumBox,remove); $("invoice-items").append(row);
 row.querySelectorAll("input,select").forEach(field=>field.addEventListener("input",updateInvoiceTotals));
 remove.addEventListener("click",()=>{const neighbour=row.nextElementSibling||row.previousElementSibling;row.remove();updateInvoiceTotals();(neighbour?.querySelector("input")||$("invoice-add-item")).focus();}); updateInvoiceTotals();
}
function invoiceItemAmounts(row){ // miktar binde bire, fiyat kuruşa metinden çevrilir; hesap yalnızca tam sayıyla yapılır
 const quantity=/^(\d{1,6})(?:[.,](\d{1,3}))?$/.exec(row.querySelector(".invoice-item-quantity").value.trim()), price=/^(\d+)(?:\.(\d{1,2}))?$/.exec(row.querySelector(".invoice-item-price").value);
 const unitCents=price?Number(price[1])*100+Number((price[2]||"").padEnd(2,"0")):0;
 const whole=quantity?Number(quantity[1]):0, rest=quantity?Number((quantity[2]||"").padEnd(3,"0")):0, quantityMilli=whole*1000+rest;
 const scaled=rest*unitCents+500, lineCents=whole*unitCents+(scaled-scaled%1000)/1000; // sunucudaki kural: kalem yarım yukarı yuvarlanır
 if(quantityMilli<1||quantityMilli>100000000||unitCents<1||unitCents>99999999999||!Number.isSafeInteger(lineCents))return null;
 return {quantityMilli,unitCents,lineCents};
}
function invoiceItemData(){
 const result=[];
 for(const row of $("invoice-items").querySelectorAll(".invoice-item-row")){
  const description=row.querySelector(".invoice-item-description").value.trim();
  const amounts=invoiceItemAmounts(row);
  if(!description||description.length>200||!amounts)return null;
  result.push({description,quantity_milli:amounts.quantityMilli,unit:row.querySelector(".invoice-item-unit").value,unit_amount_cents:amounts.unitCents,vat_rate:Number(row.querySelector(".invoice-item-vat").value)});
 }
 return result.length?result:null;
}
function totalLine(label,cents,emphasis=false,code="TRY"){
 const line=document.createElement("div"),name=document.createElement("span"),amount=document.createElement("strong");
 if(emphasis)line.className="invoice-grand-total";
 name.textContent=label;amount.textContent=currency(cents,code);line.append(name,amount);
 return line;
}
const vatLines=(breakdown,code)=>breakdown.filter(group=>group.vat_rate>0).map(group=>totalLine(`KDV (%${group.vat_rate})`,group.vat_cents,false,code));
function vatBreakdown(subtotals){ // sunucudaki kural: KDV her oran grubu için bir kez, yarım yukarı yuvarlanır
 return [...subtotals].sort(([a],[b])=>a-b).map(([vat_rate,cents])=>{const scaled=cents*vat_rate+50;return {vat_rate,vat_cents:(scaled-scaled%100)/100};});
}
function updateInvoiceTotals(){
 let subtotal=0; const subtotals=new Map(), code=invoiceCurrency(), currencyRate=parseRate($("invoice-rate").value);
 $("invoice-items").querySelectorAll(".invoice-item-row").forEach((row,index)=>{
  const line=invoiceItemAmounts(row)?.lineCents||0, rate=Number(row.querySelector(".invoice-item-vat").value);
  row.setAttribute("aria-label",`${index+1}. kalem`); row.querySelector(".invoice-item-sum strong").textContent=currency(line,code);
  subtotal+=line; subtotals.set(rate,(subtotals.get(rate)||0)+line);
 });
 const breakdown=vatBreakdown(subtotals), total=breakdown.reduce((sum,group)=>sum+group.vat_cents,subtotal);
 $("invoice-totals").replaceChildren(totalLine("Ara toplam",subtotal,false,code),...vatLines(breakdown,code),totalLine("Genel toplam",total,true,code),...(code!=="TRY"&&currencyRate?[totalLine("TL karşılığı",toTry(total,currencyRate))]:[]));
}
async function openInvoiceDialog(invoice=null){
 if(!customersLoaded){await loadCustomerOptions();if(!customersLoaded)return;}
 editingInvoiceId=invoice?invoice.id:null;
 $("invoice-form").reset(); $("invoice-items").replaceChildren(); $("invoice-currency").value=invoice?.currency||"TRY"; showInvoiceCurrency(); if(invoice&&invoice.currency!=="TRY")$("invoice-rate").value=rateText(invoice.exchange_rate_e4);
 const select=$("invoice-customer"); select.replaceChildren(new Option("Müşteri seçin",""),...customers.map(customer=>new Option(customer.name,String(customer.id))));
 $("invoice-number-hint").hidden=Boolean(invoice); $("invoice-no-customer").hidden=customers.length>0; $("invoice-save-button").disabled=customers.length===0;
 if(invoice){
  for(const item of invoice.items)addInvoiceItem(item);
  select.value=String(invoice.customer_id);
  $("invoice-issue-date").value=invoice.issue_date; $("invoice-due-date").value=invoice.due_date; $("invoice-due-date").min=invoice.issue_date;
 }else{
  addInvoiceItem();
  $("invoice-issue-date").value=today(); $("invoice-due-date").value=today(); $("invoice-due-date").min=today();
 }
 $("invoice-dialog-eyebrow").textContent=invoice?"FATURA DÜZENLE":"FATURA OLUŞTUR";
 $("invoice-dialog-title").textContent=invoice?`${invoice.invoice_number} faturasını düzenle`:"Yeni fatura";
 $("invoice-save-button").textContent=invoice?"Değişiklikleri kaydet":"Faturayı kaydet";
 $("invoice-form-error").textContent=""; $("invoice-dialog").showModal();
}
function invoiceParty(title,party){ // satıcı veya müşteri; boş bilginin etiketi de yazılmaz
 const box=document.createElement("section"),heading=document.createElement("h3"),name=document.createElement("strong"),details=document.createElement("dl");
 heading.textContent=title;name.textContent=party.name;box.append(heading,name);
 if(party.address){const address=document.createElement("p");address.textContent=party.address;box.append(address);}
 for(const [label,value] of [["Vergi dairesi",party.tax_office],[party.tax_number?.length===11?"T.C. Kimlik No":"VKN",party.tax_number],["E-posta",party.email],["Telefon",party.phone]])if(value){const line=document.createElement("div"),term=document.createElement("dt"),text=document.createElement("dd");term.textContent=label;text.textContent=value;line.append(term,text);details.append(line);}
 if(details.childElementCount)box.append(details);
 return box;
}
function invoiceHistory(invoice){ // tahsilat, iade ve iptal; eskiden yeniye
 const entries=[...invoice.payments.map(payment=>({date:payment.payment_date,label:"Tahsilat",record:payment,cents:payment.amount_cents,remove:()=>deleteInvoicePayment(invoice,payment)})),
  ...invoice.refunds.map(refund=>({date:refund.refund_date,label:"İade",record:refund,cents:-refund.amount_cents,remove:()=>deleteInvoiceRefund(invoice,refund)}))].sort((a,b)=>a.date.localeCompare(b.date));
 if(!entries.length&&!invoice.cancelled_at){const empty=document.createElement("p");empty.className="payment-history-empty";empty.textContent="Bu faturaya henüz tahsilat girilmedi.";return empty;}
 const wrap=document.createElement("div"),table=document.createElement("table"),body=document.createElement("tbody");wrap.className="table-wrap payment-history-wrap";
 table.innerHTML="<thead><tr><th>TARİH</th><th>İŞLEM</th><th class=amount-cell>TUTAR</th><th></th></tr></thead>";
 for(const entry of entries){
  const row=document.createElement("tr"),actions=cell(""),remove=document.createElement("button"),date=formatDate(entry.date);
  remove.type="button";remove.className="row-action delete can-edit";remove.textContent="Sil";remove.setAttribute("aria-label",`${date} tarihli ${entry.label==="İade"?"iadeyi":"tahsilatı"} sil`);remove.addEventListener("click",entry.remove);
  const label=cell(entry.label);label.append(...authorLine(entry.record));actions.append(remove);const amount=cell(currency(entry.cents,invoice.currency),"amount-cell"),rate=entry.record.exchange_rate_e4;if(invoice.currency!=="TRY")amount.append(cellNote(`${currency(toTry(Math.abs(entry.cents),rate))} · kur ${rateText(rate)}`));row.append(cell(date),label,amount,actions);body.append(row);
 }
 if(invoice.cancelled_at){const row=document.createElement("tr");row.append(cell(formatTimestamp(invoice.cancelled_at)),cell("Fatura iptal edildi"),cell("—","amount-cell"),cell(""));body.append(row);}
 table.append(body);wrap.append(table);return wrap;
}
let invoiceDetailRequest=null; // pencere yalnızca son açılan faturayı gösterir; geç gelen yanıt veya hata yazılmaz
async function openInvoiceDetail(invoiceId){
 const request=new AbortController(); invoiceDetailRequest?.abort(); invoiceDetailRequest=request;
 $("invoice-detail-title").textContent="Fatura yükleniyor…"; $("invoice-detail-body").replaceChildren(); if(!$("invoice-detail-dialog").open)$("invoice-detail-dialog").showModal();
 try{
  const invoice=await api(`/api/invoices/${invoiceId}`,{signal:request.signal}); if(request.signal.aborted)return;
  const body=document.createDocumentFragment(), meta=document.createElement("div"); meta.className="invoice-detail-meta";
  for(const [label,value] of [["Düzenleme tarihi",formatDate(invoice.issue_date)],["Vade tarihi",formatDate(invoice.due_date)],["Durum",invoiceDisplayStatusLabel(invoice)],...(invoice.currency==="TRY"?[]:[["Kur",`1 ${invoice.currency} = ${rateText(invoice.exchange_rate_e4)} TL`]])]){const item=document.createElement("div"),caption=document.createElement("small"),text=document.createElement("strong");caption.textContent=label;text.textContent=value;item.append(caption,text);meta.append(item);}
  const parties=document.createElement("div");parties.className="invoice-parties";parties.append(invoiceParty("Satıcı",invoice.seller),invoiceParty("Müşteri",invoice.customer));
  body.append(parties,meta,...authorLine(invoice)); const tableWrap=document.createElement("div"); tableWrap.className="table-wrap invoice-detail-table-wrap"; const table=document.createElement("table"); table.innerHTML="<thead><tr><th>AÇIKLAMA</th><th class=amount-cell>MİKTAR</th><th class=amount-cell>BİRİM FİYAT</th><th class=amount-cell>KDV</th><th class=amount-cell>TOPLAM</th></tr></thead>"; const tbody=document.createElement("tbody");
  for(const item of invoice.items){const row=document.createElement("tr");row.append(cell(item.description),cell(`${quantityText(item.quantity_milli)} ${item.unit}`,"amount-cell"),cell(currency(item.unit_amount_cents,invoice.currency),"amount-cell"),cell(`%${item.vat_rate}`,"amount-cell"),cell(currency(item.total_cents,invoice.currency),"amount-cell"));tbody.append(row);}
  table.append(tbody);prepareCardTable(table);tableWrap.append(table);body.append(tableWrap);
  const totals=document.createElement("div");totals.className="invoice-detail-totals";
  const code=invoice.currency;totals.append(totalLine("Ara toplam",invoice.subtotal_cents,false,code),...vatLines(invoice.vat_breakdown,code),totalLine("Genel toplam",invoice.total_cents,true,code),...(code==="TRY"?[]:[totalLine("TL karşılığı",invoice.total_try_cents)]),totalLine("Toplam tahsilat",invoice.paid_cents,false,code),...(invoice.refunded_cents?[totalLine("Toplam iade",invoice.refunded_cents,false,code)]:[]),totalLine("Kalan bakiye",invoice.remaining_cents,false,code));body.append(totals);
  const historyHeading=document.createElement("h3");historyHeading.className="payment-history-heading";historyHeading.textContent="Tahsilat ve iade geçmişi";body.append(historyHeading,invoiceHistory(invoice));
  const actionWrap=document.createElement("div");actionWrap.className="invoice-detail-actions";
  const addAction=(label,className,handler)=>{const button=document.createElement("button");button.type="button";button.className=className;button.textContent=label;button.addEventListener("click",()=>handler(button));actionWrap.append(button);};
  const hasPayments=invoice.payments.length>0,isCancelled=invoice.status==="cancelled",canModify=!hasPayments&&!isCancelled;
  if(!hasPayments)addAction("Sil","danger-button can-edit",()=>deleteInvoice(invoice));
  if(!isCancelled)addAction("İptal et","secondary can-edit",()=>cancelInvoice(invoice));
  if(canModify)addAction("Düzenle","secondary can-edit",()=>openInvoiceDialog(invoice));
  addAction("⇩ PDF indir","secondary",button=>downloadReport(`/api/reports/invoices/${invoice.id}/pdf`,`fatura_${invoice.invoice_number.replace(/[^\w.-]+/g,"_")}.pdf`,button,"Hazırlanıyor…","Fatura PDF'i indirildi."));
  if(invoice.paid_cents>invoice.refunded_cents)addAction("İade et","secondary can-edit",()=>openInvoiceRefund(invoice));
  if(invoice.remaining_cents>0&&!isCancelled)addAction("＋ Tahsilat Ekle","primary can-edit",()=>openInvoicePayment(invoice));
  body.append(actionWrap); $("invoice-detail-title").textContent=invoice.invoice_number; $("invoice-detail-body").replaceChildren(body);
 }catch(error){if(request.signal.aborted)return;$("invoice-detail-title").textContent="Fatura ayrıntısı açılamadı";const note=document.createElement("p");note.className="form-error";note.textContent=error.message;$("invoice-detail-body").replaceChildren(note);}
}

function setupEntryCurrency(kind,label,invoice){ // tahsilat ve iade faturanın para birimindedir, kuru kendi gününündür
 $(`invoice-${kind}-amount-label`).textContent=`${label} (${currencyName(invoice.currency)}) *`;showRateField(`invoice-${kind}`,invoice.currency);$(`invoice-${kind}-try`).hidden=true;
}
for(const [kind,current] of [["payment",()=>activePaymentInvoice],["refund",()=>activeRefundInvoice]])for(const id of [`invoice-${kind}-amount`,`invoice-${kind}-rate`])$(id).addEventListener("input",()=>showTryHint(`invoice-${kind}`,current().currency,$(`invoice-${kind}-amount`).value));
function entryRate(kind,invoice,errorBox){ // istekle gidecek kur; geçersizse iletiyi yazar ve null döner
 if(invoice.currency==="TRY")return {};
 const rate=parseRate($(`invoice-${kind}-rate`).value);if(rate)return {exchange_rate_e4:rate};
 errorBox.textContent=rateError(invoice.currency);$(`invoice-${kind}-rate`).focus();return null;
}
async function openInvoicePayment(invoice){
 if(!await loadCategories())return;
 activePaymentInvoice=invoice; $("invoice-payment-form").reset(); setupEntryCurrency("payment","Tahsilat tutarı",invoice); $("invoice-payment-title").textContent=`Tahsilat ekle · ${invoice.invoice_number}`;
 $("invoice-payment-balance").textContent=`Kalan bakiye: ${currency(invoice.remaining_cents,invoice.currency)}`;
 const amount=$("invoice-payment-amount"); amount.min="0.01"; amount.max=(invoice.remaining_cents/100).toFixed(2); amount.value=(invoice.remaining_cents/100).toFixed(2);
 const paymentDate=$("invoice-payment-date"); paymentDate.value=today(); paymentDate.min=invoice.issue_date; paymentDate.max=today(); fillCategorySelect($("invoice-payment-category"),categoriesOf("income"),defaultCategory("income")?.id); $("invoice-payment-error").textContent=""; $("invoice-payment-dialog").showModal(); amount.focus();
}

function openInvoiceRefund(invoice){
 const refundable=invoice.paid_cents-invoice.refunded_cents, amount=$("invoice-refund-amount"), refundDate=$("invoice-refund-date");
 activeRefundInvoice=invoice; $("invoice-refund-form").reset(); setupEntryCurrency("refund","İade tutarı",invoice); $("invoice-refund-error").textContent="";
 $("invoice-refund-title").textContent=`İade et · ${invoice.invoice_number}`; $("invoice-refund-balance").textContent=`İade edilebilir tahsilat: ${currency(refundable,invoice.currency)}`;
 amount.min="0.01"; amount.max=(refundable/100).toFixed(2); amount.value=amount.max;
 refundDate.value=today(); refundDate.min=invoice.payments[0].payment_date; refundDate.max=today(); $("invoice-refund-dialog").showModal(); amount.focus();
}

for(const id of ["invoice-add-button","invoice-empty-add"])$(id).addEventListener("click",()=>openInvoiceDialog());
for(const id of ["invoice-close-dialog","invoice-cancel-dialog"])$(id).addEventListener("click",()=>$("invoice-dialog").close());
$("invoice-add-item").addEventListener("click",()=>addInvoiceItem());
$("invoice-add-customer").addEventListener("click",event=>{
 event.preventDefault(); $("invoice-dialog").close(); location.hash="customers"; renderRoute();
 $("customer-add-button").focus(); openCustomerDialog();
});
$("invoice-issue-date").addEventListener("change",()=>{$("invoice-due-date").min=$("invoice-issue-date").value;if($("invoice-due-date").value<$("invoice-issue-date").value)$("invoice-due-date").value=$("invoice-issue-date").value;});
$("invoice-detail-close").addEventListener("click",()=>$("invoice-detail-dialog").close());
$("invoice-detail-dialog").addEventListener("close",()=>{if(!$("invoice-detail-dialog").open)invoiceDetailRequest?.abort();}); // olay geç gelir; pencere yeniden açıldıysa yeni istek sürer
for(const id of ["invoice-payment-close","invoice-payment-cancel"])$(id).addEventListener("click",()=>$("invoice-payment-dialog").close());
$("invoice-payment-form").addEventListener("submit",async event=>{
 event.preventDefault(); $("invoice-payment-error").textContent="";
 const amountText=$("invoice-payment-amount").value, paymentDate=$("invoice-payment-date").value;
 if(!/^\d+(?:\.\d{1,2})?$/.test(amountText)){ $("invoice-payment-error").textContent="Geçerli bir tahsilat tutarı girin (en fazla iki ondalık basamak).";return; }
 const amountCents=Math.round(Number(amountText)*100);
 if(!Number.isSafeInteger(amountCents)||amountCents<=0||amountCents>activePaymentInvoice.remaining_cents){$("invoice-payment-error").textContent=`Tahsilat tutarı kalan bakiyeyi (${currency(activePaymentInvoice.remaining_cents,activePaymentInvoice.currency)}) aşamaz.`;return;}
 if(!validDate(paymentDate)||paymentDate>today()){$("invoice-payment-error").textContent="Geçerli bir tahsilat tarihi girin; ileri tarih seçilemez.";return;}
 if(paymentDate<activePaymentInvoice.issue_date){$("invoice-payment-error").textContent="Tahsilat tarihi fatura tarihinden önce olamaz.";return;}
 const rate=entryRate("payment",activePaymentInvoice,$("invoice-payment-error"));if(!rate)return;
 const button=$("invoice-payment-save");button.disabled=true;button.textContent="Kaydediliyor…";
 try{const result=await api(`/api/invoices/${activePaymentInvoice.id}/payments`,{method:"POST",body:JSON.stringify({amount_cents:amountCents,...rate,payment_date:paymentDate,category_id:Number($("invoice-payment-category").value)})});const invoiceId=activePaymentInvoice.id;$("invoice-payment-dialog").close();notify(result.message||"Tahsilat kaydedildi.");await refreshView();openInvoiceDetail(invoiceId);}
 catch(error){$("invoice-payment-error").textContent=error.message;recheckCategory(error,$("invoice-payment-category"));}
 finally{button.disabled=false;button.textContent="Tahsilatı kaydet";}
});
for(const id of ["invoice-refund-close","invoice-refund-cancel"])$(id).addEventListener("click",()=>$("invoice-refund-dialog").close());
$("invoice-refund-form").addEventListener("submit",async event=>{
 event.preventDefault(); const invoice=activeRefundInvoice, refundable=invoice.paid_cents-invoice.refunded_cents, errorBox=$("invoice-refund-error"); errorBox.textContent="";
 const amount=/^(\d+)(?:\.(\d{1,2}))?$/.exec($("invoice-refund-amount").value), refundDate=$("invoice-refund-date").value, amountCents=amount?Number(amount[1])*100+Number((amount[2]||"").padEnd(2,"0")):0;
 if(amountCents<1){errorBox.textContent="Geçerli bir iade tutarı girin (en fazla iki ondalık basamak).";return;}
 if(amountCents>refundable){errorBox.textContent=`İade tutarı iade edilebilir tahsilatı (${currency(refundable,invoice.currency)}) aşamaz.`;return;}
 if(!validDate(refundDate)||refundDate>today()){errorBox.textContent="Geçerli bir iade tarihi girin; ileri tarih seçilemez.";return;}
 if(refundDate<invoice.payments[0].payment_date){errorBox.textContent="İade tarihi ilk tahsilat tarihinden önce olamaz.";return;}
 const rate=entryRate("refund",invoice,errorBox);if(!rate)return;
 const button=$("invoice-refund-save");button.disabled=true;button.textContent="Kaydediliyor…";
 try{const result=await api(`/api/invoices/${invoice.id}/refunds`,{method:"POST",body:JSON.stringify({amount_cents:amountCents,...rate,refund_date:refundDate})});$("invoice-refund-dialog").close();notify(result.message);await refreshView();openInvoiceDetail(invoice.id);}
 catch(error){errorBox.textContent=error.message;}
 finally{button.disabled=false;button.textContent="İadeyi kaydet";}
});
$("invoice-form").addEventListener("submit",async event=>{
 event.preventDefault(); $("invoice-form-error").textContent="";
 const items=invoiceItemData();
 if(!$("invoice-customer").value){$("invoice-form-error").textContent="Lütfen bir müşteri seçin.";$("invoice-customer").focus();return;}
 if(!items){$("invoice-form-error").textContent="Her kalem için açıklama, geçerli birim fiyat ve miktar girin (en çok 100000; en fazla üç ondalık, ör. 1,5).";return;}
 const issueDate=$("invoice-issue-date").value,dueDate=$("invoice-due-date").value;
 if(!issueDate||!dueDate||dueDate<issueDate){$("invoice-form-error").textContent="Vade tarihi düzenleme tarihinden önce olamaz.";return;}
 const code=invoiceCurrency(),rate=parseRate($("invoice-rate").value);
 if(code!=="TRY"&&!rate){$("invoice-form-error").textContent=rateError(code);$("invoice-rate").focus();return;}
 const payload={customer_id:Number($("invoice-customer").value),currency:code,...(code==="TRY"?{}:{exchange_rate_e4:rate}),issue_date:issueDate,due_date:dueDate,items};
 const button=$("invoice-save-button");button.disabled=true;button.textContent="Kaydediliyor…";
 const editing=editingInvoiceId;
 try{
  if(editing){await api(`/api/invoices/${editing}`,{method:"PUT",body:JSON.stringify(payload)});await refreshView();$("invoice-dialog").close();notify("Fatura güncellendi.");openInvoiceDetail(editing);}
  else{const saved=await api("/api/invoices",{method:"POST",body:JSON.stringify(payload)});await refreshView();$("invoice-dialog").close();notify(`${saved.invoice_number} numaralı fatura oluşturuldu.`);openInvoiceDetail(saved.id);}
 }
 catch(error){$("invoice-form-error").textContent=error.message;}
 finally{button.disabled=customers.length===0;button.textContent=editing?"Değişiklikleri kaydet":"Faturayı kaydet";}
});

function setupDashboardFilters(){
 const monthSelect=$("dashboard-month"),yearSelect=$("dashboard-year"),[currentYear,currentMonth]=today().split("-").map(Number);
 monthSelect.replaceChildren(...monthNames.map((name,index)=>new Option(name,String(index+1))));
 yearSelect.replaceChildren(...Array.from({length:7},(_,index)=>currentYear+1-index).map(year=>new Option(String(year),String(year))));
 monthSelect.value=String(currentMonth);yearSelect.value=String(currentYear);
}
function compactMoney(cents){return new Intl.NumberFormat("tr-TR",{notation:"compact",maximumFractionDigits:1}).format(cents/100);}
const charts={};
function chartTheme(){
 const css=getComputedStyle(document.documentElement),read=name=>css.getPropertyValue(name).trim();
 return {income:read("--chart-income"),expense:read("--chart-expense"),net:read("--chart-net"),grid:read("--chart-grid"),label:read("--chart-label"),text:read("--text"),textSoft:read("--text-soft"),page:read("--page"),surface:read("--surface"),font:getComputedStyle(document.body).fontFamily,slices:[1,2,3,4,5,6].map(index=>read(`--chart-${index}`))};
}
function dropChart(key){if(charts[key]){charts[key].destroy();delete charts[key];}}
function mountChart(key,canvasId,config,theme){
 dropChart(key);
 if(typeof Chart==="undefined"){notify("Grafik kütüphanesi yüklenemedi.");return null;}
 Chart.defaults.font.family=theme.font;Chart.defaults.color=theme.label;
 charts[key]=new Chart($(canvasId),config);return charts[key];
}
function drawMonthlyChart(series,theme){
 const empty=$("monthly-chart-empty"),wrap=$("monthly-chart-wrap");
 if(!series.some(item=>item.income_cents||item.expense_cents)){dropChart("monthly");wrap.hidden=true;empty.hidden=false;return;}
 wrap.hidden=false;empty.hidden=true;
 mountChart("monthly","monthly-chart",{type:"bar",
  data:{labels:series.map(item=>item.month_name.slice(0,3)),datasets:[
   {label:"Gelir",data:series.map(item=>item.income_cents),backgroundColor:theme.income,borderRadius:3,maxBarThickness:16},
   {label:"Gider",data:series.map(item=>item.expense_cents),backgroundColor:theme.expense,borderRadius:3,maxBarThickness:16}]},
  options:{responsive:true,maintainAspectRatio:false,animation:{duration:350},
   plugins:{legend:{display:false},tooltip:{callbacks:{title:items=>series[items[0].dataIndex].month_name,label:item=>`${item.dataset.label}: ${currency(item.parsed.y)}`}}},
   scales:{x:{grid:{display:false},ticks:{color:theme.label}},y:{beginAtZero:true,border:{display:false},grid:{color:theme.grid},ticks:{color:theme.label,maxTicksLimit:5,callback:value=>compactMoney(value)}}}}},theme);
}
function drawNetChart(series,theme){
 const empty=$("net-chart-empty"),wrap=$("net-chart-wrap");
 if(!series.some(item=>item.income_cents||item.expense_cents)){dropChart("net");wrap.hidden=true;empty.hidden=false;return;}
 wrap.hidden=false;empty.hidden=true;
 const pointColors=series.map(item=>item.net_cents<0?theme.expense:theme.net);
 mountChart("net","net-chart",{type:"line",
  data:{labels:series.map(item=>item.month_name.slice(0,3)),datasets:[{label:"Kâr / zarar",data:series.map(item=>item.net_cents),borderColor:theme.net,borderWidth:2.5,pointRadius:4,pointHoverRadius:6,pointBackgroundColor:pointColors,pointBorderColor:pointColors,tension:0}]},
  options:{responsive:true,maintainAspectRatio:false,animation:{duration:350},
   plugins:{legend:{display:false},tooltip:{callbacks:{title:items=>series[items[0].dataIndex].month_name,label:item=>`${item.parsed.y<0?"Zarar":"Kâr"}: ${currency(Math.abs(item.parsed.y))}`}}},
   scales:{x:{grid:{display:false},ticks:{color:theme.label}},y:{border:{display:false},grid:{color:context=>context.tick.value===0?theme.label:theme.grid},ticks:{color:theme.label,maxTicksLimit:5,callback:value=>compactMoney(value)}}}}},theme);
}
// Kategori sayısı sınırsızdır: altı ana renk bitince aynı renklerin koyu ve açık tonlarına geçilir.
const mixColor=(color,other,ratio)=>`#${[1,3,5].map(at=>Math.round(parseInt(color.slice(at,at+2),16)*(1-ratio)+parseInt(other.slice(at,at+2),16)*ratio).toString(16).padStart(2,"0")).join("")}`;
function sliceColor(index,theme){
 const base=theme.slices[index%theme.slices.length],[other,ratio]=[[theme.text,0],[theme.text,.4],[theme.page,.45],[theme.text,.68]][Math.floor(index/theme.slices.length)%4];
 return mixColor(base,other,ratio);
}
function wrapText(text,length){ // grafik ipucu tuvalin dışına taşamaz; uzun ad satırlara bölünür
 const lines=[""];
 for(const word of text.split(" ").flatMap(part=>part.match(new RegExp(`.{1,${length}}`,"gu"))||[]))if(!lines.at(-1))lines[lines.length-1]=word;else if(`${lines.at(-1)} ${word}`.length<=length)lines[lines.length-1]+=` ${word}`;else lines.push(word);
 return lines;
}
function drawCategoryChart(breakdown,totalCents,theme){
 const wrap=$("category-chart-wrap"),empty=$("category-chart-empty"),legend=$("category-legend");legend.replaceChildren();
 if(!breakdown.length||totalCents<=0){dropChart("category");wrap.hidden=true;empty.hidden=false;return;}
 wrap.hidden=false;empty.hidden=true;
 const colors=breakdown.map((item,index)=>sliceColor(index,theme));
 const centerText={id:"donutCenter",beforeDatasetsDraw(chart){const {ctx,chartArea}=chart,x=(chartArea.left+chartArea.right)/2,y=(chartArea.top+chartArea.bottom)/2;ctx.save();ctx.textAlign="center";ctx.fillStyle=theme.text;const total=currency(totalCents),room=(chartArea.right-chartArea.left)*.72-14;ctx.font=`700 16px ${theme.font}`;const size=Math.min(16,16*room/ctx.measureText(total).width);ctx.font=`700 ${size}px ${theme.font}`;ctx.fillText(total,x,y-1);ctx.fillStyle=theme.textSoft;ctx.font=`10px ${theme.font}`;ctx.fillText("Toplam gider",x,y+17);ctx.restore();}};
 mountChart("category","category-chart",{type:"doughnut",
  data:{labels:breakdown.map(item=>item.category),datasets:[{data:breakdown.map(item=>item.cents),backgroundColor:colors,borderColor:theme.surface,borderWidth:breakdown.length>1?1:0,hoverOffset:4}]},
  options:{responsive:true,maintainAspectRatio:false,cutout:"72%",animation:{duration:350},
   plugins:{legend:{display:false},tooltip:{callbacks:{title:items=>wrapText(breakdown[items[0].dataIndex].category,Math.max(8,Math.floor(items[0].chart.width/8.5))),label:item=>`${currency(item.parsed)} (${breakdown[item.dataIndex].percentage}%)`}}}},
  plugins:[centerText]},theme);
 breakdown.forEach((item,index)=>{
  const line=document.createElement("li");line.className="category-legend-item";const swatch=document.createElement("i");swatch.style.setProperty("--slice-color",colors[index]);const name=document.createElement("span");name.textContent=item.category;const amount=document.createElement("strong");amount.textContent=`${currency(item.cents)} · ${item.percentage}%`;line.append(swatch,name,amount);legend.append(line);
 });
 if(legend.scrollHeight>legend.clientHeight)legend.tabIndex=0;else legend.removeAttribute("tabindex"); // kaydırılan liste klavyeyle de kaydırılabilsin
}
function renderChartTables(series,year){
 const hasData=series.some(item=>item.income_cents||item.expense_cents);
 const fill=(rowsId,cellsOf)=>$(rowsId).replaceChildren(...series.map(item=>{const row=document.createElement("tr"),month=document.createElement("th");month.scope="row";month.textContent=item.month_name;row.append(month,...cellsOf(item));return row;}));
 $("monthly-chart-data").hidden=!hasData;$("net-chart-data").hidden=!hasData;
 $("monthly-chart-data-caption").textContent=`${year} yılı aylık gelir ve gider tutarları`;$("net-chart-data-caption").textContent=`${year} yılı aylık kâr ve zarar tutarları`;
 fill("monthly-chart-rows",item=>[cell(currency(item.income_cents),"amount-cell"),cell(currency(item.expense_cents),"amount-cell")]);
 fill("net-chart-rows",item=>[cell(currency(item.net_cents),"amount-cell"),cell(item.net_cents<0?"Zarar":item.net_cents>0?"Kâr":"—")]);
}
function drawDashboardCharts(){
 if(!lastDashboard)return;
 const theme=chartTheme();
 drawMonthlyChart(lastDashboard.series,theme);drawNetChart(lastDashboard.series,theme);drawCategoryChart(lastDashboard.breakdown,lastDashboard.totalCents,theme);
}
function renderDashboardTables(lists){
 const recent=$("dashboard-recent-rows");recent.replaceChildren();
 for(const record of lists.recent_transactions){const row=document.createElement("tr"),description=cell("","recent-description");const title=document.createElement("strong"),sub=document.createElement("small");title.textContent=record.description;sub.textContent=record.category;description.append(title,sub);const dateCell=cell(formatDate(record.date),"recent-date");const amountCell=cell(`${record.type==="income"?"+":"−"}${currency(record.cents)}`,`amount-cell ${record.type==="income"?"dashboard-income-text":"dashboard-expense-text"}`);row.append(description,dateCell,amountCell);recent.append(row);}
 $("dashboard-recent-empty").hidden=lists.recent_transactions.length>0;
 const pending=$("dashboard-pending-rows");pending.replaceChildren();
 for(const invoice of lists.pending_invoices){const row=document.createElement("tr"),name=cell("");name.className="pending-invoice-name";const customer=document.createElement("strong"),number=document.createElement("small");customer.textContent=invoice.customer_name;number.textContent=invoice.invoice_number;name.append(customer,number);const due=cell("");const dueLabel=document.createElement("span");dueLabel.textContent=formatDate(invoice.due_date);if(invoice.is_overdue){due.className="overdue-date-cell";const late=document.createElement("small");late.textContent="Gecikmiş";due.append(dueLabel," ",late);}else due.append(dueLabel);const remaining=cell(currency(invoice.remaining_cents,invoice.currency),"amount-cell");row.append(name,due,remaining);row.tabIndex=0;row.setAttribute("role","button");row.setAttribute("aria-label",`${invoice.invoice_number}, ${invoice.customer_name}, vade ${formatDate(invoice.due_date)}${invoice.is_overdue?", gecikmiş":""}, kalan ${currency(invoice.remaining_cents,invoice.currency)}, ayrıntıyı aç`);row.addEventListener("click",()=>openInvoiceDetail(invoice.id));row.addEventListener("keydown",event=>{if(event.key==="Enter"||event.key===" "){event.preventDefault();openInvoiceDetail(invoice.id);}});pending.append(row);}
 $("dashboard-pending-empty").hidden=lists.pending_invoices.length>0;
}
async function loadDashboard(){
 const year=$("dashboard-year").value,month=$("dashboard-month").value,feedback=$("dashboard-error"),request=new AbortController();
 dashboardRequest?.abort();dashboardRequest=request;
 feedback.hidden=false;feedback.className="dashboard-feedback is-loading";$("dashboard-error-text").textContent="Özet yükleniyor…";$("dashboard-retry").hidden=true;
 try{
  const data=await api(`/api/dashboard/summary?year=${encodeURIComponent(year)}&month=${encodeURIComponent(month)}`,{signal:request.signal}),cards=data.cards,period=data.period,series=data.charts.monthly_series;
  $("dashboard-content").hidden=false;
  $("dashboard-income").textContent=currency(cards.income_cents);$("dashboard-expense").textContent=currency(cards.expense_cents);$("dashboard-net").textContent=currency(cards.net_cents);$("dashboard-pending").textContent=currency(cards.pending_receivables_cents);
  $("dashboard-net").classList.toggle("negative-total",cards.net_cents<0);$("dashboard-net-caption").textContent=cards.net_cents<0?"Negatif dönem farkı · zarar":cards.net_cents>0?"Pozitif dönem farkı · kâr":"Gelir ve gider dengede";
  $("dashboard-pending-caption").textContent=cards.overdue_receivables_cents>0?`${currency(cards.overdue_receivables_cents)} vadesi geçmiş`:"Ay filtresinden bağımsız tüm açık faturalar";
  $("monthly-chart-caption").textContent=`${period.year} yılının 12 aylık görünümü`;$("net-chart-caption").textContent=`${period.year} · aylık gelir eksi gider`;$("category-chart-caption").textContent=`${period.month_name} ${period.year} giderleri`;
  $("dashboard-recent-caption").textContent=`${period.month_name} ${period.year} içindeki son beş kayıt`;
  lastDashboard={series,breakdown:data.charts.categories_breakdown,totalCents:cards.expense_cents};renderChartTables(series,period.year);drawDashboardCharts();renderDashboardTables(data.lists);
  feedback.hidden=true;
 }catch(error){if(request.signal.aborted)return;
  // Eski ayın tutarları seçili ayın verisi sanılmasın: başarılı bir yanıt gelene kadar içerik gizli kalır.
  $("dashboard-content").hidden=true;lastDashboard=null;
  feedback.className="dashboard-feedback is-error";$("dashboard-error-text").textContent=`Özet paneli yüklenemedi: ${error.message}`;$("dashboard-retry").hidden=false;
 }
}
async function retryDashboard(){
 await loadDashboard();
 if(document.activeElement===document.body)($("dashboard-retry").hidden?$("dashboard-month"):$("dashboard-retry")).focus();
}

function setReportMonths(first,last=first){ // YYYY-AA: ilk ayın başından son ayın sonuna
 const [year,month]=last.split("-").map(Number);
 $("report-from").value=`${first}-01`;$("report-to").value=`${last}-${new Date(Date.UTC(year,month,0)).getUTCDate()}`;
}
function setupReports(){
 const thisMonth=()=>today().slice(0,7), lastMonth=()=>{const [year,month]=thisMonth().split("-").map(Number);return new Date(Date.UTC(year,month-2,1)).toISOString().slice(0,7);};
 for(const [id,months] of [["report-this-month",()=>[thisMonth()]],["report-last-month",()=>[lastMonth()]],["report-this-year",()=>[`${today().slice(0,4)}-01`,`${today().slice(0,4)}-12`]]])$(id).addEventListener("click",()=>{setReportMonths(...months());loadReport();});
 for(const id of ["report-from","report-to"])$(id).addEventListener("change",loadReport);
 const range=(from,to)=>new URLSearchParams({[from]:$("report-from").value,[to]:$("report-to").value});
 $("report-pdf").addEventListener("click",event=>downloadReport(`/api/reports/summary/pdf?${range("date_from","date_to")}`,"mali_ozet.pdf",event.currentTarget,"Hazırlanıyor…","PDF raporu indirildi."));
 $("report-transactions").addEventListener("click",event=>downloadReport(`/api/reports/transactions/export?${range("date_from","date_to")}`,"hesap_islemler.csv",event.currentTarget,"Hazırlanıyor…","İşlemler CSV olarak indirildi."));
 $("report-invoices").addEventListener("click",event=>downloadReport(`/api/reports/invoices/export?${range("issued_from","issued_to")}`,"hesap_faturalar.csv",event.currentTarget,"Hazırlanıyor…","Faturalar CSV olarak indirildi."));
 setReportMonths(thisMonth());
}
function showReport({period,cards,charts:{monthly_series:series,categories_breakdown:breakdown}}){
 for(const name of ["income","expense","net"])$(`report-${name}`).textContent=currency(cards[`${name}_cents`]);
 $("report-count").textContent=numberText(period.transaction_count);$("report-net").classList.toggle("negative-total",cards.net_cents<0);
 $("report-net-caption").textContent=cards.net_cents<0?"Gelir − gider · zarar":cards.net_cents>0?"Gelir − gider · kâr":"Gelir ve gider dengede";
 // Tek tam ay seçilince sunucu karşılaştırma için bütün yılı verir.
 $("report-months-caption").textContent=series.length===12&&!period.title.includes("–")?`${series[0].year} yılının ayları`:period.title;$("report-categories-caption").textContent=period.title;
 const fill=(id,rows)=>$(id).replaceChildren(...rows.map(cells=>{const row=document.createElement("tr");row.append(...cells.map((text,index)=>cell(text,index?"amount-cell":"")));return row;}));
 fill("report-month-rows",series.map(item=>[`${item.month_name} ${item.year}`,currency(item.income_cents),currency(item.expense_cents),currency(item.net_cents)]));
 fill("report-category-rows",breakdown.map(item=>[item.category,currency(item.cents),`%${numberText(item.percentage)}`]));
 $("report-category-empty").hidden=breakdown.length>0;
}
async function loadReport(){
 const request=new AbortController(),errorBox=$("report-error"),params=new URLSearchParams({date_from:$("report-from").value,date_to:$("report-to").value});
 reportRequest?.abort();reportRequest=request;
 const finish=(message="")=>{errorBox.textContent=message;errorBox.hidden=!message;$("report-content").hidden=!!message;for(const id of ["report-pdf","report-transactions","report-invoices"])$(id).disabled=!!message;};
 try{const report=await api(`/api/reports/summary?${params}`,{signal:request.signal});if(request.signal.aborted)return;showReport(report);finish();}
 catch(error){if(!request.signal.aborted)finish(error.message);} // eski dönemin tutarları yeni tarihlerin altında kalmasın
}
function saveBlob(blob,name){
 const url=URL.createObjectURL(blob),link=document.createElement("a");
 link.href=url;link.download=name;document.body.append(link);link.click();link.remove();
 setTimeout(()=>URL.revokeObjectURL(url),1500);
}
async function downloadReport(path,fallbackName,button,busyLabel,doneMessage){
 const label=button?button.textContent:"";
 if(button){button.disabled=true;button.textContent=busyLabel;}
 try{
  const response=await fetch(path,{headers:businessHeader()});
  if(response.status===401){location.href="/giris";return;}
  if(!response.ok){const result=await response.json().catch(()=>({}));throw new Error(result.error||"Dosya oluşturulamadı.");}
  const match=/filename="?([^";]+)"?/i.exec(response.headers.get("Content-Disposition")||"");
  saveBlob(await response.blob(),match?match[1]:fallbackName);
  notify(doneMessage);
 }catch(error){notify(error.message);}
 finally{if(button){button.disabled=false;button.textContent=label;}}
}
function downloadListCsv(list,path,fallbackName,button,doneMessage){
 list.applyPendingFilter(); // gecikmesi dolmamış arama listeye de hemen uygulansın
 downloadReport(`${path}${list.query()}`,fallbackName,button,"Hazırlanıyor…",doneMessage); // limit/page yok: bütün sayfalar iner
}
$("transactions-csv-button").addEventListener("click",event=>downloadListCsv(lists.transactions,"/api/reports/transactions/export","hesap_islemler.csv",event.currentTarget,"İşlemler CSV olarak indirildi."));
$("invoices-csv-button").addEventListener("click",event=>downloadListCsv(lists.invoices,"/api/reports/invoices/export","hesap_faturalar.csv",event.currentTarget,"Faturalar CSV olarak indirildi."));

// CSV'den aktarma: dosyayı sunucu denetler, burada yalnızca önizlenir; seçilen satırlar tek istekte kaydedilir.
const importKinds={
 transactions:{title:"CSV'den işlem aktar",noun:"işlem",hint:"Sütunlar: Tarih, İşlem Türü (Gelir veya Gider), Kategori, Açıklama, Tutar (TL). Döviz için ayrıca: Para Birimi, Kur, Tutar (Döviz). Bu sayfadan indirilen CSV dosyası da kullanılabilir. Kategoriler önceden tanımlı olmalıdır.",
  sample:"Tarih;İşlem Türü;Kategori;Açıklama;Tutar (TL)\r\n31.01.2026;Gelir;Hizmet geliri;Örnek satış;1.234,56\r\n",sampleName:"ornek_islemler.csv",
  columns:[["TARİH",record=>formatDate(record.date)],["TÜR",record=>record.type==="income"?"Gelir":"Gider"],["KATEGORİ",record=>record.category],["AÇIKLAMA",record=>record.description],["TUTAR",record=>`${currency(record.cents)}${record.foreign_cents?` (${currency(record.foreign_cents,record.currency)})`:""}`]]},
 customers:{title:"CSV'den müşteri aktar",noun:"müşteri",hint:"Zorunlu sütun: Ad Soyad / Ünvan. İsteğe bağlı: E-posta, Telefon, Adres, Vergi Dairesi, Vergi No.",
  sample:"Ad Soyad / Ünvan;E-posta;Telefon;Adres;Vergi Dairesi;Vergi No\r\nÖrnek Ltd.;bilgi@example.com;0212 000 00 00;Örnek Sokak No: 1;Kadıköy;1234567890\r\n",sampleName:"ornek_musteriler.csv",
  columns:[["AD SOYAD / ÜNVAN",record=>record.name],["E-POSTA",record=>record.email||"—"],["TELEFON",record=>record.phone||"—"],["ADRES",record=>record.address||"—"],["VERGİ NO",record=>[record.tax_office,record.tax_number].filter(Boolean).join(" · ")||"—"]]},
};
let importKind=null, importRows=[], importRequest=0;
async function readTextFile(file){ // Türkçe Excel "CSV" olarak UTF-8 yerine Windows-1254, "Unicode metin" olarak UTF-16 kaydeder
 const bytes=new Uint8Array(await file.arrayBuffer());
 if(bytes[0]===0xFF&&bytes[1]===0xFE)return new TextDecoder("utf-16le").decode(bytes);
 try{return new TextDecoder("utf-8",{fatal:true}).decode(bytes);}catch{return new TextDecoder("windows-1254").decode(bytes);}
}
function clearImportPreview(){importRequest++;importRows=[];$("import-preview").hidden=true;$("import-rows").replaceChildren();$("import-error").textContent="";updateImportSelection();}
function openImport(kind){
 importKind=importKinds[kind];importKind.path=`/api/imports/${kind}`;$("import-form").reset();clearImportPreview();
 $("import-title").textContent=importKind.title;$("import-hint").textContent=importKind.hint;$("import-dialog").showModal();
}
function updateImportSelection(){
 const usable=importRows.filter(row=>row.record),selected=usable.filter(row=>row.selected).length,button=$("import-save"),all=$("import-all");
 button.disabled=!selected;button.textContent=selected?`${selected} kaydı aktar`:"Seçilenleri aktar";
 all.checked=selected>0&&selected===usable.length;all.indeterminate=selected>0&&selected<usable.length;all.disabled=!usable.length;
}
function showImportPreview(rows){
 // Hatalı satırlar en üstte, sonra olası tekrarlar: uzun dosyada gözden kaçmasın.
 const rank=row=>row.error?0:row.duplicate?1:2, duplicates=rows.filter(row=>row.duplicate).length, errors=rows.filter(row=>row.error).length;
 importRows=rows.map(row=>({...row,selected:!row.error&&!row.duplicate})).sort((a,b)=>rank(a)-rank(b)||a.line-b.line);
 $("import-summary").textContent=[`${rows.length} satır okundu.`,errors?`${errors} satır hatalı, aktarılamaz.`:"",duplicates?`${duplicates} satır olası tekrar; aktarmak isterseniz seçin.`:""].filter(Boolean).join(" ");
 $("import-head").replaceChildren($("import-all").closest("th"),...["SATIR",...importKind.columns.map(([name])=>name),"DURUM"].map(name=>{const th=document.createElement("th");th.textContent=name;return th;}));
 $("import-rows").replaceChildren(...importRows.map(row=>{
  const line=document.createElement("tr"),select=cell("");
  if(row.error){const message=cell(row.error,"import-row-error");message.colSpan=importKind.columns.length+1;line.append(select,cell(row.line),message);return line;}
  const box=document.createElement("input");box.type="checkbox";box.setAttribute("aria-label",`${row.line}. satırı aktar`);box.checked=row.selected;box.addEventListener("change",()=>{row.selected=box.checked;updateImportSelection();});row.box=box;
  select.append(box);line.append(select,cell(row.line),...importKind.columns.map(([,value])=>cell(value(row.record))),cell(row.duplicate?"Olası tekrar":"Hazır",row.duplicate?"import-row-duplicate":""));return line;
 }));
 $("import-preview").hidden=false;updateImportSelection();
}
for(const kind of ["transactions","customers"])$(`${kind}-import-button`).addEventListener("click",()=>openImport(kind));
for(const id of ["import-close","import-cancel"])$(id).addEventListener("click",()=>$("import-dialog").close());
$("import-all").addEventListener("change",event=>{for(const row of importRows)if(row.record)row.selected=row.box.checked=event.target.checked;updateImportSelection();});
$("import-sample").addEventListener("click",()=>saveBlob(new Blob(["\ufeff",importKind.sample],{type:"text/csv"}),importKind.sampleName));
$("import-file").addEventListener("change",async event=>{
 const file=event.target.files[0];clearImportPreview();if(!file)return;
 if(file.size>5_000_000){$("import-error").textContent="Dosya çok büyük; daha küçük dosyalara bölün.";return;}
 const request=importRequest;
 try{const csv=await readTextFile(file),result=await api(`${importKind.path}/preview`,{method:"POST",body:JSON.stringify({csv})});if(request===importRequest)showImportPreview(result.rows);}
 catch(error){if(request===importRequest)$("import-error").textContent=error.message;}
});
$("import-form").addEventListener("submit",async event=>{
 event.preventDefault();const records=importRows.filter(row=>row.record&&row.selected).map(row=>row.record),button=$("import-save");if(!records.length)return;
 button.disabled=true;button.textContent="Aktarılıyor…";$("import-error").textContent="";$("import-file").disabled=true;
 try{const result=await api(importKind.path,{method:"POST",body:JSON.stringify({records})});$("import-dialog").close();notify(`${result.imported} ${importKind.noun} aktarıldı.`);refreshView();if(importKind===importKinds.customers)loadCustomerOptions();}
 catch(error){$("import-error").textContent=`Hiçbir kayıt aktarılmadı. ${error.message}`;}
 finally{$("import-file").disabled=false;updateImportSelection();}
});

async function cancelInvoice(invoice){
 const refundCents=invoice.paid_cents-invoice.refunded_cents, refundNote=refundCents?`\n\nTahsil edilen ${currency(refundCents,invoice.currency)} müşteriye bugün iade edilmiş sayılır ve gider olarak kaydedilir. Tahsilat geçmişi silinmez.`:"";
 if(!confirm(`${invoice.invoice_number} numaralı fatura iptal edilsin mi?\nİptal edilen fatura düzenlenemez ve tahsilat alınamaz.${refundNote}`))return;
 const refund={refund_cents:refundCents};
 if(refundCents&&invoice.currency!=="TRY"){
  const text=prompt(`Bugünkü iade kuru: 1 ${invoice.currency} kaç TL?`);if(text===null)return;
  refund.exchange_rate_e4=parseRate(text);if(!refund.exchange_rate_e4){notify(rateError(invoice.currency));return;}
 }
 try{
  const result=await api(`/api/invoices/${invoice.id}/cancel`,{method:"POST",body:JSON.stringify(refund)});
  notify(result.message||"Fatura iptal edildi.");
  await refreshView();
  openInvoiceDetail(invoice.id);
 }catch(error){notify(error.message);if(error.status===409)openInvoiceDetail(invoice.id);} // tutar bu arada değişmiş olabilir
}
async function deleteInvoice(invoice){
 if(!confirm(`${invoice.invoice_number} numaralı fatura kalıcı olarak silinsin mi?\nBu işlem geri alınamaz.`))return;
 try{
  await api(`/api/invoices/${invoice.id}`,{method:"DELETE"});
  $("invoice-detail-dialog").close();
  notify("Fatura silindi.");
  await refreshView();
 }catch(error){notify(error.message);}
}

async function deleteInvoiceRefund(invoice,refund){
 if(!confirm(`${formatDate(refund.refund_date)} tarihli ${currency(refund.amount_cents,invoice.currency)} tutarındaki iade silinsin mi?\nİlgili gider kaydı da kaldırılır.`))return;
 try{
  const result=await api(`/api/invoices/${invoice.id}/refunds/${refund.id}`,{method:"DELETE"});
  notify(result.message);
  await refreshView();
  openInvoiceDetail(invoice.id);
 }catch(error){notify(error.message);}
}
async function deleteInvoicePayment(invoice,payment){
 if(!confirm(`${formatDate(payment.payment_date)} tarihli ${currency(payment.amount_cents,invoice.currency)} tutarındaki tahsilat silinsin mi?\nİlgili gelir kaydı da kaldırılır ve fatura bakiyesi güncellenir.`))return;
 try{
  const result=await api(`/api/invoices/${invoice.id}/payments/${payment.id}`,{method:"DELETE"});
  notify(result.message||"Tahsilat silindi.");
  await refreshView();
  openInvoiceDetail(invoice.id);
 }catch(error){notify(error.message);}
}

// Kategori yönetimi. Liste yenilenince satırlar yeniden kurulur; activeCategory odağın hangi satıra döneceğini bilir.
function categoryRow(category,isLast){
 const row=document.createElement("li"),text=document.createElement("div"),name=document.createElement("strong"),count=document.createElement("small"),actions=document.createElement("div");
 row.dataset.id=category.id; name.textContent=category.name; count.textContent=`${numberText(category.transaction_count)} kayıt`; text.append(name,count); actions.className="category-actions";
 for(const [label,action,handler] of [["Ad değiştir","rename",openCategoryForm],["Sil","delete",openCategoryDelete]]){
  const button=document.createElement("button");button.type="button";button.className=`row-action ${action==="delete"?"delete":""}`;button.dataset.action=action;button.textContent=label;button.setAttribute("aria-label",`${category.name}: ${label}`);button.disabled=isLast&&action==="delete";button.addEventListener("click",()=>handler(category));actions.append(button);
 }
 if(isLast){const reason=document.createElement("small");reason.textContent=`Tek ${categoryTypes[category.type].toLocaleLowerCase("tr-TR")} kategorisi olduğu için silinemez.`;text.append(reason);}
 row.append(text,actions); return row;
}
function renderCategoryManager(){
 const hadFocus=$("category-lists").contains(document.activeElement);
 for(const type of Object.keys(categoryTypes)){const list=categoriesOf(type);$(`${type}-categories`).replaceChildren(...list.map(category=>categoryRow(category,list.length===1)));}
 if(hadFocus)focusActiveCategory();
}
function focusActiveCategory(){
 if(!activeCategory||!$("category-dialog").open)return;
 const {id,type,action}=activeCategory,button=$(`${type}-categories`).querySelector(`[data-id="${id}"] [data-action="${action}"]`);
 (button&&!button.disabled?button:$(`category-add-${type}`)).focus();
}
function openCategoryForm({id=null,type,name=""}){
 activeCategory={id,type,action:"rename"}; const kind=categoryTypes[type].toLocaleLowerCase("tr-TR"); $("category-form-title").textContent=id?"Kategorinin adını değiştir":`Yeni ${kind} kategorisi`;
 $("category-form-hint").textContent=id?`“${name}” kategorisindeki kayıtlar yeni adla görünür.`:`Kategori, ${kind} kayıtlarında ve filtrelerde kullanılabilir.`;
 $("category-name").value=name; $("category-form-error").textContent=""; $("category-form-dialog").showModal(); $("category-name").select();
}
function openCategoryDelete({id,type}){
 activeCategory={id,type,action:"delete"}; $("category-delete-target").value=""; $("category-delete-error").textContent=""; showCategoryDelete(); $("category-delete-dialog").showModal();
}
function showCategoryDelete(){ // pencere açıkken kayıt sayısı değişirse yeniden çağrılır
 const category=categoryById(activeCategory.id); if(!category){$("category-delete-dialog").close();return;}
 const count=category.transaction_count,target=$("category-delete-target"),kind=categoryTypes[category.type].toLocaleLowerCase("tr-TR");
 $("category-delete-copy").textContent=count?`“${category.name}” kategorisinde ${numberText(count)} kayıt var. Kategori silinmeden önce bu kayıtlar seçtiğiniz ${kind} kategorisine taşınır; tutarları ve tarihleri değişmez.`:`“${category.name}” kategorisinde kayıt yok. Kategori kalıcı olarak silinir.`;
 fillCategorySelect(target,categoriesOf(category.type).filter(item=>item!==category),target.value); $("category-delete-move").hidden=target.disabled=!count;
 $("category-delete-confirm").textContent=count?`${numberText(count)} kaydı taşı ve sil`:"Evet, sil";
}
$("categories-button").addEventListener("click",async()=>{if(await loadCategories())$("category-dialog").showModal();});
$("category-close").addEventListener("click",()=>$("category-dialog").close());
for(const type of Object.keys(categoryTypes))$(`category-add-${type}`).addEventListener("click",()=>openCategoryForm({type}));
for(const name of ["category-form","category-delete"]){
 for(const id of [`${name}-close`,`${name}-cancel`])$(id).addEventListener("click",()=>$(`${name}-dialog`).close());
 $(`${name}-dialog`).addEventListener("close",focusActiveCategory);
}
$("category-form").addEventListener("submit",async event=>{
 event.preventDefault(); const button=$("category-form-save"),{id,type}=activeCategory,name=$("category-name").value.trim(); if(button.disabled)return;
 $("category-form-error").textContent=""; if(!name){$("category-form-error").textContent="Kategori adını girin.";$("category-name").focus();return;}
 button.disabled=true;
 try{
  await api(id?`/api/categories/${id}`:"/api/categories",{method:id?"PUT":"POST",body:JSON.stringify(id?{name}:{name,type})});
  $("category-form-dialog").close(); notify(id?"Kategorinin adı değiştirildi.":`“${name}” kategorisi eklendi.`); await loadCategories(); refreshView();
 }catch(error){$("category-form-error").textContent=error.message;$("category-name").focus();if(error.status===404)loadCategories();}
 finally{button.disabled=false;}
});
$("category-delete-form").addEventListener("submit",async event=>{
 event.preventDefault(); const button=$("category-delete-confirm"),category=categoryById(activeCategory.id),target=categoryById($("category-delete-target").value); if(button.disabled||!category)return;
 button.disabled=true; $("category-delete-error").textContent="";
 try{
  const {moved}=await api(`/api/categories/${category.id}${target?`?move_to=${target.id}`:""}`,{method:"DELETE"});
  $("category-delete-dialog").close(); notify(moved?`“${category.name}” silindi; ${numberText(moved)} kayıt “${target.name}” kategorisine taşındı.`:`“${category.name}” kategorisi silindi.`); await loadCategories(); refreshView();
 }catch(error){
  $("category-delete-error").textContent=error.message; if(error.status)await loadCategories();
  if(!$("category-delete-dialog").open)notify(error.message); // kategori başka yerde silinmiş, pencere kapandı
 }finally{button.disabled=false;}
});

// Şifre değiştirme. Pencere her kapandığında alanlar temizlenir ve şifreler yeniden gizlenir.
let passwordVisit=0; // yanıt beklenirken pencere kapanırsa sonuç, sonradan açılan pencereye yazılmaz
function setPasswordVisible(toggle,visible){
 toggle.previousElementSibling.type=visible?"text":"password"; toggle.textContent=visible?"Gizle":"Göster";
 toggle.setAttribute("aria-label",`${toggle.dataset.field} ${visible?"gizle":"göster"}`);
}
const passwordToggles=document.querySelectorAll(".password-toggle");
passwordToggles.forEach(toggle=>toggle.addEventListener("click",()=>setPasswordVisible(toggle,toggle.previousElementSibling.type==="password")));
function showPasswordError(message,focusId){$("password-form-error").textContent=message;$(focusId).focus();}
$("password-button").addEventListener("click",()=>{$("password-dialog").showModal();$("password-current").focus();});
for(const id of ["password-close-dialog","password-cancel-dialog"])$(id).addEventListener("click",()=>$("password-dialog").close());
$("password-dialog").addEventListener("close",()=>{
 passwordVisit++; $("password-form").reset(); $("password-form-error").textContent="";
 passwordToggles.forEach(toggle=>setPasswordVisible(toggle,false)); $("password-button").focus();
});
$("password-form").addEventListener("submit",async event=>{
 event.preventDefault(); const button=$("password-save-button"); if(button.disabled)return;
 const current=$("password-current").value,next=$("password-new").value,visit=passwordVisit; $("password-form-error").textContent="";
 if(!current){showPasswordError("Mevcut şifrenizi girin.","password-current");return;}
 if([...next].length<8||next.length>128){showPasswordError("Yeni şifre 8-128 karakter olmalı.","password-new");return;}
 if(next===current){showPasswordError("Yeni şifre mevcut şifreyle aynı olamaz.","password-new");return;}
 if(next!==$("password-repeat").value){showPasswordError("Yeni şifreler eşleşmiyor.","password-repeat");return;}
 let result,failure; button.disabled=true; button.textContent="Kaydediliyor…";
 try{result=await api("/api/auth/password",{method:"POST",body:JSON.stringify({current_password:current,new_password:next})});}
 catch(error){failure=error;}
 finally{button.disabled=false;button.textContent="Şifreyi değiştir";}
 const waiting=visit===passwordVisit&&$("password-dialog").open;
 if(failure&&waiting){showPasswordError(failure.message,failure.status===403?"password-current":failure.status===400?"password-new":"password-save-button");return;}
 if(waiting)$("password-dialog").close();
 notify(failure?`Şifre değiştirilemedi: ${failure.message}`:result.message);
});

// Kurtarma kodu. Kod yalnızca pencerede durur; "Kodu sakladım" onayı verilmeden pencere kapanmaz.
const warnBeforeLeaving=event=>{event.preventDefault();event.returnValue="";};
function openRecoveryDialog(){$("recovery-dialog").showModal();$("recovery-password").focus();}
function showRecoveryCode(code){
 if(!$("recovery-dialog").open)$("recovery-dialog").showModal(); // beklerken kapatıldıysa: eski kod artık geçersiz, yenisi görülmeli
 $("recovery-form").reset(); $("recovery-form").hidden=$("recovery-close-dialog").hidden=true; $("recovery-code-panel").hidden=false;
 $("recovery-dialog-title").textContent="Kurtarma kodunuzu saklayın"; $("recovery-code-value").value=code;
 window.addEventListener("beforeunload",warnBeforeLeaving); $("recovery-code-value").focus(); $("recovery-code-value").select();
}
$("recovery-open").addEventListener("click",()=>{$("password-dialog").close();openRecoveryDialog();});
$("recovery-reminder-open").addEventListener("click",openRecoveryDialog);
for(const id of ["recovery-close-dialog","recovery-cancel-dialog"])$(id).addEventListener("click",()=>$("recovery-dialog").close());
function askToConfirmCode(){$("recovery-code-status").textContent="Kapatmadan önce kodu saklayıp “Kodu sakladım” kutusunu işaretleyin.";}
$("recovery-dialog").addEventListener("cancel",event=>{if($("recovery-code-value").value){event.preventDefault();askToConfirmCode();}});
$("recovery-dialog").addEventListener("close",()=>{
 // Tarayıcı ikinci Esc'de cancel olayını atlayabilir; kod onaylanmadıysa pencere geri açılır.
 if($("recovery-code-value").value){if(!$("recovery-dialog").open)$("recovery-dialog").showModal();$("recovery-code-value").focus();askToConfirmCode();return;}
 $("recovery-form").reset(); $("recovery-form-error").textContent=""; passwordToggles.forEach(toggle=>setPasswordVisible(toggle,false));
 $("recovery-form").hidden=$("recovery-close-dialog").hidden=false; $("recovery-code-panel").hidden=true;
 ($("recovery-reminder").hidden?$("password-button"):$("recovery-reminder-open")).focus();
});
$("recovery-form").addEventListener("submit",async event=>{
 event.preventDefault(); const button=$("recovery-save-button"),current=$("recovery-password").value; if(button.disabled)return;
 $("recovery-form-error").textContent="";
 if(!current){$("recovery-form-error").textContent="Mevcut şifrenizi girin.";$("recovery-password").focus();return;}
 let result,failure; button.disabled=true; button.textContent="Oluşturuluyor…";
 try{result=await api("/api/auth/recovery-code",{method:"POST",body:JSON.stringify({current_password:current})});}
 catch(error){failure=error;}
 finally{button.disabled=false;button.textContent="Kod oluştur";}
 if(!failure){setRecoveryState(true);$("recovery-reminder").hidden=true;showRecoveryCode(result.recovery_code);return;}
 if(!$("recovery-dialog").open){notify(`Kurtarma kodu oluşturulamadı: ${failure.message}`);return;}
 $("recovery-form-error").textContent=failure.message; (failure.status===403||failure.status===400?$("recovery-password"):button).focus();
});
$("recovery-code-copy").addEventListener("click",async()=>{
 try{await navigator.clipboard.writeText($("recovery-code-value").value);$("recovery-code-status").textContent="Kod kopyalandı.";}
 catch(error){$("recovery-code-status").textContent="Kod kopyalanamadı. Seçili kodu elle kopyalayın veya bir yere yazın.";$("recovery-code-value").focus();$("recovery-code-value").select();}
});
$("recovery-code-saved").addEventListener("change",event=>{$("recovery-code-done").disabled=!event.target.checked;});
$("recovery-code-done").addEventListener("click",()=>{
 $("recovery-code-value").value=""; $("recovery-code-status").textContent=""; $("recovery-code-saved").checked=false; $("recovery-code-done").disabled=true;
 window.removeEventListener("beforeunload",warnBeforeLeaving); setRecoveryState(true); $("recovery-dialog").close();
});
