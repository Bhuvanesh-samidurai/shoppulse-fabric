import { createRoot } from 'react-dom/client';
import { App } from './App';
import fixtures from './data/fixtures.json';
import type { AppData } from './data/types';
import './styles.css';

createRoot(document.getElementById('root')!).render(<App data={fixtures as unknown as AppData} source="Sample data from Dev" />);
