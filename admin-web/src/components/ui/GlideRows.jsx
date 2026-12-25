import { Component, createRef } from 'react';

import { play, still } from '../../lib/motion.js';

/* The rows of a live list (v1.12.63: "New fires stand out"): a new one slides
 * in and glows once, and the others glide to their new place, so an Admin sees
 * what came and what moved. Its rows carry `data-row`, their record's id.
 *
 * `list` names what is listed: with another tab, filter or page every row is
 * another, and nothing moves. `isNew(id)` says which records only just came:
 * they glow, and also when the whole list comes in with them, as an empty one
 * does with its first fire.
 *
 * Places are taken within the list: a message that opens above it moves the
 * list, not its rows. */
export default class GlideRows extends Component {
  host = createRef();

  gliding = [];

  componentDidMount() {
    this.rows.forEach((row) => { if (this.props.isNew?.(row.dataset.row)) arrive(row, true); });
  }

  getSnapshotBeforeUpdate(before) {
    return still() || before.list !== this.props.list ? null : this.places();
  }

  componentDidUpdate(before, state, was) {
    if (!was) return;
    this.gliding.forEach((glide) => glide?.cancel());
    const now = this.places();
    this.gliding = this.rows.map((row) => {
      const { row: id } = row.dataset;
      const from = was.get(id);
      if (from == null) {
        arrive(row, this.props.isNew?.(id));
        return null;
      }
      const by = from - now.get(id);
      return Math.abs(by) < 1 ? null : play(row, [
        { transform: `translateY(${by}px)` },
        { transform: 'none' },
      ], { duration: 450 });
    });
  }

  get rows() {
    return [...this.host.current?.querySelectorAll(':scope > [data-row]') ?? []];
  }

  places() {
    const top = this.host.current.getBoundingClientRect().top;
    return new Map(this.rows.map((row) => [row.dataset.row, row.getBoundingClientRect().top - top]));
  }

  render() {
    const { as: Tag = 'ul', list, isNew, children, ...rest } = this.props;
    return <Tag ref={this.host} {...rest}>{children}</Tag>;
  }
}

function arrive(row, glows) {
  play(row, [
    { opacity: 0, transform: `translateY(${glows ? -40 : 0}px)` },
    { opacity: 1, transform: 'none' },
  ], { duration: 450 });
  if (!glows) return;
  play(row, [
    { outline: '0px solid var(--accent)', outlineOffset: '0px' },
    { outline: '3px solid var(--accent)', outlineOffset: '-3px', offset: 0.3 },
    { outline: '3px solid var(--accent)', outlineOffset: '-3px', offset: 0.6 },
    { outline: '0px solid var(--accent)', outlineOffset: '0px' },
  ], { duration: 1500, easing: 'linear' });
}
