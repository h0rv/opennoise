import type { Genre, GenreDetail } from './catalog';

export function renderLineage(
  { genre, lineage }: GenreDetail,
  genres: ReadonlyMap<string, Genre>,
  escape: (value: string) => string,
): string {
  const heading = `<h2>${escape(genre.name)}</h2>`;
  if (!lineage) return heading;

  const names = (ids?: string[]) =>
    (ids ?? [])
      .map((id) => genres.get(id))
      .filter((genre) => genre !== undefined)
      .slice(0, 2);
  const parents = names(lineage.parents);
  const influences = names(lineage.influences).slice(0, 3 - parents.length);
  const offshoots = names(lineage.offshoots);
  const nodes = (items: Genre[], role: string) =>
    items
      .map(
        ({ id, name }) =>
          `<li class="lineage-node lineage-${role.toLowerCase()}"><button data-kind="genre" data-id="${escape(id)}" aria-label="${role}: ${escape(name)}">${escape(name)}</button></li>`,
      )
      .join('');
  const origins = nodes(parents, 'Parent') + nodes(influences, 'Influence');
  const descendants = nodes(offshoots, 'Offshoot');
  if (!origins && !descendants) return heading;

  return `<div class="lineage" role="group" aria-label="Genre lineage">
    ${origins ? `<ul class="lineage-row lineage-origins" aria-label="Origins">${origins}</ul>` : ''}
    ${heading}
    ${descendants ? `<ul class="lineage-row lineage-offshoots" aria-label="Offshoots">${descendants}</ul>` : ''}
  </div>`;
}
