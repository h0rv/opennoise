import assert from 'node:assert/strict';
import test from 'node:test';
import { renderLineage } from '../src/lineage.ts';

const genres = new Map(
  ['selected', 'parent', 'other-parent', 'influence', 'other-influence', 'offshoot'].map((id) => [
    id,
    { id, name: id },
  ]),
);
const genre = genres.get('selected');
const render = (lineage) => renderLineage({ genre, lineage }, genres, (name) => name);

test('places parents and influences before the selection and offshoots after it', () => {
  const html = render({
    parents: ['unknown', 'parent', 'other-parent'],
    influences: ['influence', 'other-influence'],
    offshoots: ['offshoot'],
  });
  const links = [...html.matchAll(/data-kind="genre" data-id="([^"]+)"/g)].map((link) => link[1]);
  assert.deepEqual(links, ['parent', 'other-parent', 'influence', 'offshoot']);
  assert.match(
    html,
    /lineage-origins.*lineage-influence.*\s+<h2>selected<\/h2>\s+.*lineage-offshoots/,
  );
});

test('keeps the normal heading and omits the diagram when no relation resolves', () => {
  assert.equal(render(undefined), '<h2>selected</h2>');
  assert.equal(render({ offshoots: ['unknown'] }), '<h2>selected</h2>');
});
