import { useState } from 'react';
import { FLAG_TYPES, type FlagType, type WriteBack } from '../data/writeback';
import { useProcessing } from './ui';

export interface Flag { type: FlagType; comment: string; saved: boolean }
export const flagLabel = (f: string) => f.replace('_', ' ').toLowerCase();

export function FlagChip({ flag }: { flag: Flag }) {
  return <span className="chip" title={flag.comment}>⚑ {flagLabel(flag.type)}{flag.saved ? '' : ' (demo)'}</span>;
}

export function FlagDialog({ orderId, detail, writeBack, onDone, onClose }: {
  orderId: string; detail: string; writeBack: WriteBack; onDone: (flag: Flag, message: string) => void; onClose: () => void;
}) {
  const [type, setType] = useState<FlagType>('INVESTIGATE');
  const [comment, setComment] = useState('');
  const [error, setError] = useState('');
  const { run, overlay, busy } = useProcessing();
  return (
    <div className="modal" role="dialog" aria-modal="true" aria-label={`Flag order ${orderId.slice(0, 8)}`}>
      <form className="card" onSubmit={(e) => {
        e.preventDefault();
        setError('');
        run(
          ['Checking the input', 'Saving the flag', 'Updating the table'],
          () => writeBack.deliveryFlag({ order_id: orderId, flag_type: type, comment: comment.trim() || null }),
          (result) => onDone({ type, comment: comment.trim(), saved: result.saved }, result.message),
          (err) => setError(err.message),
        );
      }}>
        <h2>Flag order <code>{orderId.slice(0, 8)}</code></h2>
        <p className="muted">{detail}</p>
        <label>Flag type
          <select value={type} onChange={(e) => setType(e.target.value as FlagType)}>
            {FLAG_TYPES.map((f) => <option key={f} value={f}>{flagLabel(f)}</option>)}
          </select>
        </label>
        <label>Comment
          <input value={comment} maxLength={400} onChange={(e) => setComment(e.target.value)} />
        </label>
        <div className="toolbar">
          <button type="submit" className="primary" disabled={busy}>Add flag</button>
          <button type="button" onClick={onClose} disabled={busy}>Cancel</button>
        </div>
        {error && <p className="toast" role="alert">{error}</p>}
        {overlay}
      </form>
    </div>
  );
}
