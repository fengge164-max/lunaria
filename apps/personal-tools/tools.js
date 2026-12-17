const byId = id => document.getElementById(id);
const dateStart = byId('date-start');
const dateEnd = byId('date-end');
const dateResult = byId('date-result');
const form = byId('date-form');
const today = new Date();
const localToday = [
  today.getFullYear(),
  String(today.getMonth() + 1).padStart(2, '0'),
  String(today.getDate()).padStart(2, '0'),
].join('-');
dateStart.value = localToday;
dateEnd.value = localToday;

function calculate() {
  // 日期输入值是 UTC 零点，跨夏令时仍按整天计算。
  const days = (dateEnd.valueAsNumber - dateStart.valueAsNumber) / 86400000;
  if (!Number.isFinite(days)) {
    dateResult.replaceChildren();
    return;
  }
  const prefix = document.createElement('span');
  prefix.textContent = days < 0 ? '结束日比起始日早 ' : '相隔 ';
  if (days < 0) prefix.className = 'reversed';
  const number = document.createElement('strong');
  number.textContent = Math.abs(days);
  if (number.textContent.length > 5) number.className = 'long';
  const unit = document.createElement('span');
  unit.textContent = ' 天';
  dateResult.replaceChildren(prefix, number, unit);
}

form.addEventListener('input', () => dateResult.replaceChildren());
form.addEventListener('submit', event => {
  event.preventDefault();
  calculate();
});
calculate();

// 农历仅作对照，设备缺少对应的日历数据时仍可计算公历日差。
const lunar = new Intl.DateTimeFormat('zh-CN-u-ca-chinese', {
  month: 'long', day: 'numeric', timeZone: 'UTC',
});
if (lunar.resolvedOptions().calendar === 'chinese') {
  const digits = '一二三四五六七八九十';
  function lunarDate(input) {
    if (!Number.isFinite(input.valueAsNumber)) return '';
    let parts;
    try {
      parts = lunar.formatToParts(input.valueAsNumber);
    } catch {
      // 部分浏览器的农历支持范围小于日期输入范围。
      return '';
    }
    const month = parts.find(part => part.type === 'month')?.value;
    const day = Number(parts.find(part => part.type === 'day')?.value);
    if (!month || !(day >= 1 && day <= 30)) return '';
    const name = day === 20 ? '二十' : day === 30 ? '三十'
      : ['初', '十', '廿'][Math.floor((day - 1) / 10)] + digits[(day - 1) % 10];
    return `农历${month}${name}`;
  }
  for (const side of ['start', 'end']) {
    const input = byId(`date-${side}`);
    const note = byId(`lunar-${side}`);
    const update = () => { note.textContent = lunarDate(input); };
    input.addEventListener('input', update);
    update();
  }
}
