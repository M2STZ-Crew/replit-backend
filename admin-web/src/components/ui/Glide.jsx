import { Component, createRef } from 'react';

import { glideFrom } from '../../lib/motion.js';

/* What marks a choice, the menu's highlight or the line under a tab, glides
 * from the old choice to the new one (v1.12.63: "Pages flow"). `at` names the
 * choice, and the mark is the one element inside with `data-glide`, which each
 * choice draws for itself. `onMove(host, before)` hears of each new choice.
 *
 * Where the mark was is read from the screen just before the change, so a
 * second choice made while it is on its way starts from there, and nothing has
 * to be measured when the window or a list moves. Only a class can look at the
 * page at that moment. */
export default class Glide extends Component {
  host = createRef();

  getSnapshotBeforeUpdate(before) {
    return before.at === this.props.at ? null : this.mark?.getBoundingClientRect() ?? null;
  }

  componentDidUpdate(before, state, was) {
    if (before.at === this.props.at) return;
    if (was) glideFrom(this.mark, was);
    this.props.onMove?.(this.host.current, before.at);
  }

  get mark() {
    return this.host.current?.querySelector('[data-glide]');
  }

  render() {
    const { as: Tag = 'div', at, onMove, children, ...rest } = this.props;
    return <Tag ref={this.host} {...rest}>{children}</Tag>;
  }
}
