/** Reads a typed question by rules: which topic, and which warehouse, state, category or period. No language model. */
import type { Filters } from './metrics';
import type { AppData } from './types';

export type Topic =
  | 'sales' | 'category' | 'delayed' | 'slow' | 'reorder' | 'happy'
  | 'ontime' | 'returns' | 'states' | 'stock' | 'risk' | 'forecast' | 'missing' | 'unknown';

export interface Parsed { topic: Topic; why: boolean; filters: Partial<Filters> }

/** The first rule that matches wins, so the narrower topics come first. */
const RULES: [Topic, RegExp][] = [
  ['missing', /\b(profit|margin|cost price|target|budget|marketing|campaign|competitor)/],
  ['risk', /\b(risk|likely to be late|going to be late|will be late)/],
  ['forecast', /\b(forecast|predict|expect|demand|next (week|month))/],
  ['reorder', /\b(re ?order|restock|replenish|order more|low stock|run(ning)? out|out of stock)/],
  ['stock', /\b(stock|inventory)/],
  ['returns', /\b(return|refund)/],
  ['happy', /\b(happy|unhappy|review|rating|star|feedback|complain|satisf|sentiment)/],
  ['ontime', /\b(on time|punctual|otif|delivery performance)/],
  ['delayed', /\b(delay|late|overdue|stuck)/],
  ['slow', /\b(slow|fast|pick|shipping time|ship time|handling|warehouse performance)/],
  ['category', /\b(categor|product|item|sells? (the )?(most|best)|best sell|top sell)/],
  ['states', /\b(state|region|where)/],
  ['sales', /\b(sale|sold|revenue|turnover|order|money|earn|business|doing|performance|summary|overview)/],
];

const plain = (s: string) =>
  s.toLowerCase().replace(/ü/g, 'ue').replace(/&|\band\b/g, ' ').replace(/[^a-z0-9]+/g, ' ').trim();
const has = (text: string, phrase: string) => ` ${text} `.includes(` ${phrase} `);
const fixed = (category: string) => plain(category.replaceAll('_', ' ')).replace(/\bfashio\b/, 'fashion').replace('costruction', 'construction');

export function parse(question: string, data: AppData): Parsed {
  let text = plain(question).replace(/\bmunich\b/g, 'muenchen');
  const filters: Partial<Filters> = {};

  const period = text.match(/\b(?:last|past) (7|14|30|90) days\b/);
  if (period) filters.days = Number(period[1]);
  else if (/\b(last|past|this) week\b/.test(text)) filters.days = 7;
  else if (/\b(last|past|this) month\b/.test(text)) filters.days = 30;
  else if (/\b(last|past|this) quarter\b/.test(text)) filters.days = 90;
  else if (/\b(all time|overall|so far|ever|all data)\b/.test(text)) filters.days = 0;
  if (filters.days !== undefined) text = text.replace(/\b(?:last|past|this) (?:(?:7|14|30|90) days|week|month|quarter)\b/, ' ').trim();

  // The longest category name that appears wins ("fashion shoes" before "shoes").
  const category = [...new Set(data.orders.map((o) => o.category).filter((c): c is string => !!c && c !== 'unknown'))]
    .sort((a, b) => b.length - a.length).find((c) => has(text, fixed(c)));
  if (category) {
    filters.category = category;
    text = ` ${text} `.replace(` ${fixed(category)} `, ' ').trim();
  }

  // "to Hamburg" is the customer's state; "Hamburg" alone is the warehouse.
  const state = [...data.regions.map((r) => r.name)].sort((a, b) => b.length - a.length)
    .find((r) => has(text, plain(r)));
  const warehouse = data.warehouses.find((w) => has(text, plain(w.name.replace('Fulfilment ', ''))) || has(text, plain(w.city)));
  if (state && (!warehouse || new RegExp(`\\b(to|state|state of|customers in) ${plain(state)}\\b`).test(text))) filters.region = state;
  else if (warehouse) filters.warehouse = warehouse.code;

  const topic = RULES.find(([, rule]) => rule.test(text))?.[0]
    ?? (Object.keys(filters).length ? 'sales' : 'unknown');
  return { topic, why: /^why\b/.test(plain(question)), filters };
}
