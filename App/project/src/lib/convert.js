/** Looks an old section up in the bundled tables. Null if the old code has no such section. */
export const convert = (tables, code, input) => {
  const table = tables.codes[code];
  const number = /^\s*(\d{1,3})\s*([a-z]{0,2})/i.exec(input || "");
  if (!table || !number) return null;
  const key = `${Number(number[1])}${number[2].toUpperCase()}`;
  const entry = table.sections[key];
  if (!entry) return null;
  const to = entry.to.map(([n, section, title]) => ({ n, section, title }));
  const offence = to.map((t) => (table.new === "BNS" ? tables.offences[t.n] || tables.offences[t.section] : null)).find(Boolean)?.[0];
  return {
    code,
    old: { n: key, short: table.short, title: entry.t },
    newCode: table.new,
    newShort: table.newShort,
    to,
    note: entry.note,
    offence: offence && { cognizable: offence[0], bailable: offence[1], court: offence[2], punishment: offence[3] },
  };
};
