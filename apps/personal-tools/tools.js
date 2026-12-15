const byId = (id) => document.getElementById(id);
const dateStart = byId("date-start");
const dateEnd = byId("date-end");
const dateResult = byId("date-result");
const today = new Date();
const localToday = [
  today.getFullYear(),
  String(today.getMonth() + 1).padStart(2, "0"),
  String(today.getDate()).padStart(2, "0"),
].join("-");
dateStart.value = localToday;
dateEnd.value = localToday;
byId("date-form").addEventListener("input", () => {
  dateResult.textContent = "";
});
byId("date-form").addEventListener("submit", (event) => {
  event.preventDefault();
  // Date inputs expose UTC midnight, so a daylight-saving transition is still one day.
  const days = (dateEnd.valueAsNumber - dateStart.valueAsNumber) / 86400000;
  if (!Number.isFinite(days)) return;
  dateResult.textContent =
    days < 0 ? `结束日比起始日早 ${Math.abs(days)} 天` : `相隔 ${days} 天`;
});
