import { describe, expect, it } from 'vitest';
import { answer } from '../components/Chat';
import fixtures from './fixtures.json';
import { parse } from './ask';
import { NO_FILTERS } from './metrics';
import type { AppData } from './types';

const data = fixtures as unknown as AppData;
const last = data.meta[0].lastOrderDate;

describe('typed questions', () => {
  it('finds the topic and what to narrow to', () => {
    expect(parse('How many orders were late in Hamburg last month?', data)).toMatchObject({ topic: 'delayed', filters: { warehouse: 'HAM', days: 30 } });
    expect(parse('sales of health and beauty to Bayern', data)).toMatchObject({ topic: 'sales', filters: { category: 'health_beauty', region: 'Bayern' } });
    expect(parse('what should we restock in Munich', data)).toMatchObject({ topic: 'reorder', filters: { warehouse: 'MUC' } });
    expect(parse('what is our profit margin', data).topic).toBe('missing');
    expect(parse('tell me a joke', data).topic).toBe('unknown');
    expect(parse('why are sales down', data)).toMatchObject({ topic: 'sales', why: true });
  });

  it('answers every topic from the data without failing', () => {
    for (const q of ['sales', 'top category', 'late orders', 'slowest warehouse', 'reorder', 'reviews', 'on time', 'returns',
      'which state', 'stock', 'late risk', 'forecast', 'profit', 'hello', 'sales in Dortmund last 7 days']) {
      expect(answer(q, data, NO_FILTERS, last).text.length, q).toBeGreaterThan(10);
    }
  });
});
