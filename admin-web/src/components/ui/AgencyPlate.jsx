import Icon from './Icon.jsx';

/* An organization's plate (01 · Agency plate 382:141): its agency's glyph,
 * white on the agency's own colour. Never shown without the organization's
 * name, since Fire Volunteer and BFP share one. */
const PLATE = {
  fire_volunteer: { icon: 'fire', tone: 'fire' },
  bfp: { icon: 'fire', tone: 'fire' },
  police: { icon: 'police', tone: 'police' },
  medical: { icon: 'medical', tone: 'medical' },
  barangay: { icon: 'barangay', tone: 'barangay' },
};

export default function AgencyPlate({ agency }) {
  const plate = PLATE[agency] ?? { icon: 'organization', tone: 'neutral' };
  return (
    <span className={`rpl-plate rpl-plate--${plate.tone}`} aria-hidden="true">
      <Icon name={plate.icon} size={16} />
    </span>
  );
}
