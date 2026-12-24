/* `badge` sits on the title's line (ADM-20's Dashboard: the title, then the
 * Admin's variant as a status chip). */
export default function PageHeader({
  eyebrow,
  title,
  badge,
  description,
  actions,
  children,
  titleId,
  className = '',
}) {
  const heading = <h1 className="web-page-title" id={titleId}>{title}</h1>;
  return (
    <header className={`web-page-header ${className}`.trim()}>
      <div className="web-page-header-copy">
        {eyebrow && <p className="web-eyebrow">{eyebrow}</p>}
        {badge ? <div className="web-page-title-row">{heading}{badge}</div> : heading}
        {description && <p className="web-page-description">{description}</p>}
      </div>
      {actions && <div className="web-page-header-actions">{actions}</div>}
      {children && <div className="web-page-header-content">{children}</div>}
    </header>
  );
}
