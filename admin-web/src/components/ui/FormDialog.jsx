import { useEffect, useId, useRef } from 'react';
import { t } from '../../i18n/i18n.jsx';
import ButtonFace from './ButtonFace.jsx';
import Mark from './Mark.jsx';
import useLastWord from './useLastWord.js';

/* A modal form (REPLIT (MAIN) 10 · A43, A49, A65): an eyebrow and title with
 * a close button, the fields, then a note beside Cancel and the submit
 * button. Escape closes it unless it is working. The caller owns the
 * fields' state and validation; `onSubmit` runs on submit. A step that only
 * offers choices has no `submitLabel`, so only Cancel is drawn. Once what it
 * sent is saved, its button shows a check for a moment before the window goes
 * (v1.12.63, useLastWord.js). */
export default function FormDialog({
  open,
  eyebrow,
  title,
  onClose,
  onSubmit,
  busy = false,
  error = null,
  note = null,
  submitLabel,
  busyLabel = t('Working…'),
  children,
}) {
  const dialog = useRef(null);
  const titleId = useId();
  const { up, done, finish, says } = useLastWord(open, busy, {
    eyebrow, title, note, submitLabel, children,
  });
  const leave = done ? finish : onClose;

  useEffect(() => {
    const d = dialog.current;
    if (!d) return;
    if (up && !d.open) d.showModal();
    else if (!up && d.open) d.close();
  }, [up, open]);

  return (
    <dialog
      ref={dialog}
      className="web-dialog rpl-form-dialog"
      aria-labelledby={titleId}
      onCancel={(e) => { e.preventDefault(); if (!busy) leave(); }}
    >
      <form
        className="web-dialog-panel"
        noValidate
        onSubmit={(e) => { e.preventDefault(); if (!busy && !done) onSubmit(); }}
      >
        <header className="rpl-form-dialog-head">
          <div>
            {says.eyebrow && <p className="web-dialog-eyebrow">{says.eyebrow}</p>}
            <h2 className="web-dialog-title" id={titleId}>{says.title}</h2>
          </div>
          <button type="button" className="rpl-icon-button" onClick={leave} aria-label={t('Close')} disabled={busy}>
            <Mark name="close" />
          </button>
        </header>

        {says.children}

        {error && <p className="web-dialog-error" role="alert">{error}</p>}

        <footer className="rpl-form-dialog-foot">
          {says.note && <p className="rpl-field-help">{says.note}</p>}
          <button type="button" className="web-button web-button--secondary" onClick={leave} disabled={busy}>
            {done ? t('Close') : t('Cancel')}
          </button>
          {says.submitLabel && (
            <button type="submit" className="web-button web-button--primary" disabled={busy || done}>
              <ButtonFace stage={done ? 'done' : busy ? 'working' : 'idle'} working={busyLabel}>
                {says.submitLabel}
              </ButtonFace>
            </button>
          )}
          <span className="web-sr-only" role="status">{done && t('Done')}</span>
        </footer>
      </form>
    </dialog>
  );
}
