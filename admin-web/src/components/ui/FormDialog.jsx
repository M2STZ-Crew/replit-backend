import { useEffect, useId, useRef } from 'react';
import { t } from '../../i18n/i18n.jsx';
import Mark from './Mark.jsx';

/* A modal form (REPLIT (MAIN) 10 · A43, A49, A65): an eyebrow and title with
 * a close button, the fields, then a note beside Cancel and the submit
 * button. Escape closes it unless it is working. The caller owns the
 * fields' state and validation; `onSubmit` runs on submit. A step that only
 * offers choices has no `submitLabel`, so only Cancel is drawn. */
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

  useEffect(() => {
    const d = dialog.current;
    if (!d) return;
    if (open && !d.open) d.showModal();
    else if (!open && d.open) d.close();
  }, [open]);

  return (
    <dialog
      ref={dialog}
      className="web-dialog rpl-form-dialog"
      aria-labelledby={titleId}
      onCancel={(e) => { e.preventDefault(); if (!busy) onClose(); }}
    >
      <form
        className="web-dialog-panel"
        noValidate
        onSubmit={(e) => { e.preventDefault(); if (!busy) onSubmit(); }}
      >
        <header className="rpl-form-dialog-head">
          <div>
            {eyebrow && <p className="web-dialog-eyebrow">{eyebrow}</p>}
            <h2 className="web-dialog-title" id={titleId}>{title}</h2>
          </div>
          <button type="button" className="rpl-icon-button" onClick={onClose} aria-label={t('Close')} disabled={busy}>
            <Mark name="close" />
          </button>
        </header>

        {children}

        {error && <p className="web-dialog-error" role="alert">{error}</p>}

        <footer className="rpl-form-dialog-foot">
          {note && <p className="rpl-field-help">{note}</p>}
          <button type="button" className="web-button web-button--secondary" onClick={onClose} disabled={busy}>{t('Cancel')}</button>
          {submitLabel && (
            <button type="submit" className="web-button web-button--primary" disabled={busy}>
              {busy ? busyLabel : submitLabel}
            </button>
          )}
        </footer>
      </form>
    </dialog>
  );
}
