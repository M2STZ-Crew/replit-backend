import { cautions } from '../../lib/cautions.js';
import Icon from '../ui/Icon.jsx';

/* How far to rely on the place and time of a fire, or of one report
 * (lib/cautions.js); nothing for most. */
export default function Cautions({ of }) {
  const lines = cautions(of);
  if (!lines.length) return null;
  return (
    <ul className="rpl-cautions">
      {lines.map(({ icon, text }) => (
        <li key={icon}><Icon name={icon} size={16} />{text}</li>
      ))}
    </ul>
  );
}
