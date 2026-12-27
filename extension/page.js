/**
 * Runs inside the Mishmarot tab (chrome.scripting.executeScript sends its source there), so it must
 * not use anything from outside its own body.
 *
 * Returns { found, html, departmentId }. `found` is false when the constraints page isn't on screen (signed out, or
 * a bot check). `html` is a new page built from what the import reads: employee ids and names, the
 * shift cells, the weekly notes, the week and the department. The real page also holds session
 * tokens, emails and links; copying a list of known parts keeps them in the browser.
 */
export function readConstraintsPage() {
    const week = document.querySelector('input[name="ss"]');
    const rows = [...document.querySelectorAll('tr.ilutz-row[oved-id]')];
    if (!week || !rows.some((row) => row.querySelector('td.tiv-names'))) return { found: false, html: '' };

    // A document with no window: nothing in it loads or runs
    const out = document.implementation.createHTMLDocument('');
    const add = (parent, tag, attributes, text = '') => {
        const element = out.createElement(tag);
        for (const [name, value] of Object.entries(attributes)) element.setAttribute(name, value ?? '');
        element.textContent = text;
        return parent.appendChild(element);
    };

    add(out.body, 'input', { type: 'hidden', name: 'ss', value: week.value });
    add(out.body, 'div', { class: 'dep-name' }, document.querySelector('.dep-name')?.textContent.trim());
    const table = add(out.body, 'table', {});

    for (const row of rows) {
        const outRow = add(table, 'tr', { class: 'ilutz-row', 'oved-id': row.getAttribute('oved-id') });
        const nameLink = row.querySelector('a.copyIlutsim[data-name]');
        if (nameLink) {
            add(add(outRow, 'td', {}), 'a', { class: 'copyIlutsim', 'data-name': nameLink.getAttribute('data-name') });
        }
        for (const cell of row.querySelectorAll('td.tiv-names')) {
            add(outRow, 'td', {
                class: cell.className, date: cell.getAttribute('date'), tivid: cell.getAttribute('tivid'),
            });
        }
        // Special days (absences) that hide the shift cells: the server counts them as not understood
        for (const special of row.querySelectorAll('table.addSpecielDateClass')) {
            if (!special.querySelector('td.tiv-names')) {
                add(add(outRow, 'td', {}), 'table', { class: 'addSpecielDateClass' });
            }
        }
        for (const note of row.querySelectorAll('span.color-blue-over, span.color-dark-grey')) {
            const kind = note.classList.contains('color-blue-over') ? 'color-blue-over' : 'color-dark-grey';
            const outNote = add(add(outRow, 'td', {}), 'span', { class: kind });
            // Text and line breaks only
            const walker = document.createTreeWalker(note, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT);
            while (walker.nextNode()) {
                const node = walker.currentNode;
                if (node.nodeType === Node.TEXT_NODE) outNote.append(node.data);
                else if (node.tagName === 'BR') outNote.append(out.createElement('br'));
            }
        }
    }
    // The connected department, which only the page's scripts name by id
    const departmentId = [...document.scripts]
        .map((script) => /\b(?:ShowSuitableIlutzimPerEmp_)?depId\s*=\s*['"](\d+)['"]/.exec(script.textContent)?.[1])
        .find(Boolean) ?? '';
    return { found: true, html: `<!DOCTYPE html>${out.documentElement.outerHTML}`, departmentId };
}

/**
 * Also runs inside the tab. The departments page (a_dep.asp) has a row per department, with its name and
 * "connect" links to A_dep.asp?depId=<number>. Returns [{ id, name }], empty on any other page; with
 * `connectId` it also presses that department's link. It never goes by the cells' position: the title row
 * has fewer cells than the others.
 */
export function useDepartmentsPage(connectId) {
    const text = (element) => (element?.textContent ?? '').replace(/\s+/g, ' ').trim();
    const departments = [];
    for (const row of document.querySelectorAll('tr')) {
        const link = [...row.querySelectorAll('a[href]')].find((element) => text(element) === 'התחבר');
        // A layout table around the list also "contains" the links
        if (!link || link.closest('tr') !== row) continue;
        const id = /[?&]depId=(\d+)/i.exec(link.getAttribute('href'))?.[1];
        const name = text(row.querySelector('td[data-th="שם המחלקה"]'));
        if (!id || !name) continue;
        departments.push({ id, name });
        if (id === connectId) {
            link.removeAttribute('target');  // Stay in this tab
            // After this function has answered, since the page goes away
            setTimeout(() => link.click(), 0);
        }
    }
    return departments;
}
