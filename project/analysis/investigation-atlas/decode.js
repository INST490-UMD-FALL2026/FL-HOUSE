// Local data codec only. No request, DOM mutation or external dependency.
// Call decodeInvestigation(await response.json()) once at load.
function decodeInvestigation(data) {
  if (data.schema_version !== 'investigation-v1' || data.encoding?.format !== 'column_tables_v1') {
    throw new Error('Unsupported investigation payload');
  }
  const out = {...data};
  const countKeys = data.encoding.count_columns;
  const counts = values => {
    if (!Array.isArray(values) || values.length !== countKeys.length) throw new Error('Invalid counts');
    return Object.fromEntries(countKeys.map((key, i) => [key, values[i]]));
  };
  for (const section of data.encoding.tables) {
    const {columns, rows} = data[section];
    if (new Set(columns).size !== columns.length) throw new Error('Duplicate columns');
    out[section] = rows.map(values => {
      if (values.length !== columns.length) throw new Error('Invalid row');
      const row = Object.fromEntries(columns.map((key, i) => [key, values[i]]));
      if (row.counts) row.counts = counts(row.counts);
      if (row.counties) row.counties = Object.fromEntries(Object.entries(row.counties).map(([k,v]) => [k, counts(v)]));
      return row;
    });
  }
  delete out.encoding;
  return out;
}
