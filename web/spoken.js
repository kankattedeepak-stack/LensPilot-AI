'use strict';

// Only turn explicit INR budgets and day counts into the shopping grammar.
// In particular, never infer a sign, prescription, dimension, city or coating.
function normalizeSpoken(text) {
  if (typeof text !== 'string' || text.length > 1024) return text;
  const small = 'zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen'.split(' ');
  const tens = 'twenty thirty forty fifty sixty seventy eighty ninety'.split(' ');
  const words = [...small.slice(1), ...tens, 'hundred', 'thousand'].join('|');
  const phrase = String.raw`(?:${words})\b(?:[ -](?:and )?(?:${words})\b)*`;
  const pair = parts => {
    if (parts.length === 1 && small.includes(parts[0])) return small.indexOf(parts[0]);
    const ten = tens.indexOf(parts[0]), unit = parts.length === 1 ? 0 : small.indexOf(parts[1]);
    if (ten < 0 || parts.length > 2 || unit < 0 || unit > 9) return null;
    return (ten + 2) * 10 + unit;
  };
  function number(raw) {
    if (/^\d/.test(raw)) return raw;
    let parts = raw.toLowerCase().split(/[ -]/);
    let value = 0;
    for (const [word, scale] of [['thousand', 1000], ['hundred', 100]]) {
      const index = parts.indexOf(word);
      if (index < 0) continue;
      const multiplier = pair(parts.slice(0, index));
      if (!multiplier || (scale === 100 && value && multiplier > 9)) return null;
      value += multiplier * scale;
      parts = parts.slice(index + 1);
      if (parts[0] === 'and') parts.shift();
    }
    if (!parts.length) return value;
    const remainder = pair(parts);
    return remainder === null ? null : value + remainder;
  }

  const dayCount = new RegExp(String.raw`\b(in|within) (${phrase}) (calendar )?(days?)\b`, 'gi');
  const operators = 'less than|lower than|under|below|no more than|at most|up to|upto|within|max(?:imum)?(?: budget)?|budget(?: of| is)?';
  const digits = String.raw`(?:\d{1,3}(?:,\d{3})+|\d{1,2}(?:,\d{2})+,\d{3}|\d+)(?:\.\d{1,2})?k?`;
  const money = new RegExp(String.raw`\b(${operators}) (₹\s*|(?:rs\.?|inr|rupees?) )?(${digits}|${phrase})\b(?![,.]\d)(?: (?:rupees?|inr|rs\.?)\b)?`, 'gi');
  const ambiguous = new RegExp(String.raw`^(?:[-–—]| (?:and |to |or )?(?:\d|(?:${words}|zero(?![ -]power)|point|lakh|million|crore|dollars?|pounds?|euros?|(?:calendar )?days?|hours?|mm|a half|half)\b))`, 'i');
  return text.trim().replace(/\s+/g, ' ')
    .replace(/\s+comma\s+/gi, ', ')
    .replace(/\s+question mark[?.]?$/i, '?')
    .replace(/\s+full stop\.?$/i, '.')
    .replace(dayCount, (all, op, raw, calendar, days) => {
      const n = number(raw);
      return n === null || n > 9999 ? all : op + ' ' + n + ' ' + (calendar || '') + days;
    })
    .replace(money, (all, op, currency, raw, offset, input) => {
      const after = input.slice(offset + all.length);
      // Keep "within 2 days" distinct from an inclusive money cap. Reject
      // partial readings such as "2 thousand", "two point five" or ranges.
      if (ambiguous.test(after)) return all;
      if (op.toLowerCase() === 'within' && !currency && !/ (?:rupees?|inr|rs)$/i.test(all)) return all;
      const n = number(raw);
      return n === null ? all : op + ' ₹' + n;
    });
}

if (typeof module !== 'undefined') module.exports = {normalizeSpoken};
