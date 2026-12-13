import { createRoot } from 'react-dom/client';
import { App } from './App';
import fixtures from './data/fixtures.json';
import type { AppData } from './data/types';
import { writeBackSession } from './lib/auth';
import '@fontsource-variable/plus-jakarta-sans';
import './styles.css';

const session = await writeBackSession();
createRoot(document.getElementById('root')!).render(<App data={fixtures as unknown as AppData} source="Sample data from Dev" session={session} />);
