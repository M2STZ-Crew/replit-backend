import Mark from './Mark.jsx';

/* The way back to a page's list, over its title (ADM-23): an arrow, then the
 * list's name. */
export default function BackButton({ onClick, children }) {
  return (
    <button type="button" className="rpl-text-button rpl-back" onClick={onClick}>
      <Mark name="back" />
      {children}
    </button>
  );
}
