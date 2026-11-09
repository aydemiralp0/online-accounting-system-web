"use strict";
const categories = { income: ["Hizmet geliri", "Ürün satışı", "Diğer gelirler"], expense: ["Kira", "Faturalar", "Ulaşım", "Ekipman", "Personel", "Diğer giderler"] };
const storageKey = "hesap.transactions.v1";
const $ = (id) => document.getElementById(id);
const currency = (cents) => new Intl.NumberFormat("tr-TR", { style: "currency", currency: "TRY" }).format(cents / 100);
const today = () => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,"0")}-${String(d.getDate()).padStart(2,"0")}`; };
const validDate = (value) => typeof value === "string" && /^\d{4}-\d{2}-\d{2}$/.test(value) && !Number.isNaN(Date.parse(value)) && new Date(value).toISOString().slice(0,10) === value;
let records = [], editingId = null, toastTimer;
const themeButton = $("theme-toggle");
$("logout-button").addEventListener("click", async () => {
 const button = $("logout-button"); button.disabled = true;
 try { await api("/api/auth/logout", { method: "POST" }); location.href = "/giris"; }
 catch (error) { button.disabled = false; notify(error.message); }
});
function setTheme(theme) {
 document.documentElement.dataset.theme = theme;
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

async function api(path, options = {}) {
 const response = await fetch(path, { ...options, headers: { "Content-Type": "application/json", ...(options.headers || {}) } });
 if (response.status === 401) { location.href = "/giris"; throw new Error("Oturum süreniz doldu."); }
 if (!response.ok) { const result = await response.json().catch(() => ({})); throw new Error(result.error || "Sunucu isteği tamamlanamadı."); }
 return response.status === 204 ? null : response.json();
}
function notify(message) { clearTimeout(toastTimer); $("toast").textContent = message; $("toast").hidden = false; toastTimer = setTimeout(() => $("toast").hidden = true, 4500); }
function setCategories(selected) { $("category").replaceChildren(...categories[$("type").value].map(name => new Option(name, name))); if (selected) $("category").value = selected; }
function openForm(record) { $("transaction-form").reset(); editingId = record?.id || null; $("dialog-title").textContent = record ? "İşlemi düzenle" : "Yeni işlem ekle"; $("type").value = record?.type || "income"; setCategories(record?.category); $("amount").value = record ? (record.cents / 100).toFixed(2) : ""; $("date").value = record?.date || today(); $("description").value = record?.description || ""; $("form-error").textContent = ""; $("transaction-dialog").showModal(); }
function cell(text, className) { const td = document.createElement("td"); td.textContent = text; if (className) td.className = className; return td; }
function render() {
 const query = $("search").value.trim().toLocaleLowerCase("tr-TR"), type = $("type-filter").value, month = $("month-filter").value;
 const visible = records.filter(r => (!type || r.type === type) && (!month || r.date.startsWith(month)) && `${r.description} ${r.category}`.toLocaleLowerCase("tr-TR").includes(query)).sort((a,b) => b.date.localeCompare(a.date));
 const income = visible.filter(r => r.type === "income").reduce((s,r) => s+r.cents,0), expense = visible.filter(r => r.type === "expense").reduce((s,r) => s+r.cents,0);
 $("income-total").textContent = currency(income); $("expense-total").textContent = currency(expense); $("net-total").textContent = currency(income-expense); $("net-description").textContent = income === expense ? "Gelir ve gider dengede" : income > expense ? "Pozitif dönem farkı" : "Negatif dönem farkı";
 $("count").textContent = visible.length; $("record-info").textContent = `${visible.length} kayıt görüntüleniyor`; $("rows").replaceChildren();
 for (const record of visible) {
  const tr = document.createElement("tr"), isIncome = record.type === "income";
  tr.append(cell(record.description),cell(record.category),cell(new Intl.DateTimeFormat("tr-TR").format(new Date(`${record.date}T12:00:00`))));
  const typeCell = cell(""), pill = document.createElement("span"); pill.className = `type-pill ${isIncome ? "income" : "expense"}`; pill.textContent = isIncome ? "↗ Gelir" : "↘ Gider"; typeCell.append(pill);
  tr.append(typeCell,cell(`${isIncome ? "+" : "−"}${currency(record.cents)}`,"amount-cell"));
  const actions = cell("");
  for (const [label,action] of [["Düzenle",()=>openForm(record)],["Sil",async()=>{ if (!confirm(`“${record.description}” kaydı silinsin mi?`)) return; try { await api(`/api/transactions/${record.id}`,{method:"DELETE"}); records=records.filter(r=>r.id!==record.id); render(); notify("İşlem silindi."); } catch(error) { notify(error.message); } }]]) {
   const button=document.createElement("button"); button.textContent=label; button.className=`row-action ${label==="Sil"?"delete":""}`; button.setAttribute("aria-label",`${record.description}: ${label}`); button.addEventListener("click",action); actions.append(button);
  }
  tr.append(actions); $("rows").append(tr);
 }
 $("empty").hidden=visible.length>0; $("empty").querySelector("h3").textContent=records.length?"Bu filtrelere uygun kayıt yok":"İlk kaydınızla başlayın"; $("empty").querySelector("p").textContent=records.length?"Aramanızı veya tarih ve tür filtrelerini değiştirin.":"Bir gelir veya gider ekleyerek işletmenizin mali hareketlerini takip etmeye başlayın."; $("empty-add").hidden=records.length>0;
}
async function loadRecords() {
 try {
  records=await api("/api/transactions");
  const saved=localStorage.getItem(storageKey);
  if (records.length===0 && saved) {
   const legacy=JSON.parse(saved);
   if (Array.isArray(legacy) && legacy.length) {
    await api("/api/transactions/import",{method:"POST",body:JSON.stringify(legacy)});
    records=await api("/api/transactions"); localStorage.removeItem(storageKey); notify("Önceki kayıtlar veritabanına aktarıldı.");
   }
  }
  render();
 } catch(error) { $("empty").hidden=false; $("empty").querySelector("h3").textContent="Sunucuya bağlanılamadı"; $("empty").querySelector("p").textContent="Uygulamayı README’deki komutla başlatıp sayfayı yenileyin."; notify(error.message); }
}
$("transaction-form").addEventListener("submit", async event => {
 event.preventDefault(); const amount=$("amount").value, description=$("description").value.trim(), cents=Math.round(Number(amount)*100);
 if (!description || !/^\d+(?:\.\d{1,2})?$/.test(amount) || !Number.isSafeInteger(cents) || cents<=0 || cents>99999999999 || !validDate($("date").value)) { $("form-error").textContent="Geçerli açıklama, tarih ve en fazla iki ondalık basamaklı pozitif tutar girin."; return; }
 const record={type:$("type").value,cents,date:$("date").value,category:$("category").value,description};
 try {
  const saved=await api(editingId?`/api/transactions/${editingId}`:"/api/transactions",{method:editingId?"PUT":"POST",body:JSON.stringify(record)});
  records=editingId?records.map(r=>r.id===saved.id?saved:r):[...records,saved]; $("transaction-dialog").close(); render(); notify(editingId?"İşlem güncellendi.":"İşlem kaydedildi.");
 } catch(error) { $("form-error").textContent=error.message; }
});
$("type").addEventListener("change",()=>setCategories());
for (const id of ["add-button","empty-add"]) $(id).addEventListener("click",()=>openForm());
for (const id of ["close-dialog","cancel-dialog"]) $(id).addEventListener("click",()=>$ ("transaction-dialog").close());
for (const id of ["search","type-filter","month-filter"]) $(id).addEventListener("input",render);
$("clear-filters").addEventListener("click",()=>{ for (const id of ["search","type-filter","month-filter"]) $(id).value=""; render(); });
loadRecords();
