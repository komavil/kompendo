// SPDX-License-Identifier: AGPL-3.0-or-later
/* ==========================================================================
   kompendo — interface web (vanilla JS, aucune dépendance externe, CSP script-src 'self').
   Routage par ancre : #/  #/objects?type=&cible=&etat=&q=&tri=&page=  #/object?id=&onglet=  #/search?q=
                       #/diagrams?vue=  #/changes?nature=&type=&cible=&periode=&page=  #/collections?cible=
                       #/collection?id=  #/cables?onglet=  #/targets?ajout=1  #/export  #/settings ;
                       socle : #/ports, #/access, #/system, #/updates, #/security, #/config, #/appbackup, #/alerts,
                       #/audit, #/setup, #/about, #/immuable.
   Accès : au démarrage GET /api/v1/auth/methods → assistant de premier démarrage, connexion ou appli (socle.js) ;
   un 401 en cours de route ramène à la connexion puis à la même ancre.
   Rôles : lecture (consultation, schémas, export), opérateur (+ lancer une collecte, importer un fichier, déclarer ou
   retirer un câble), administrateur (cibles et identifiants, réglages).
   Lecture seule sur les équipements : aucune action de l'interface n'écrit sur un équipement.
   Tout texte venu de l'API ou des équipements passe par des nœuds texte (h() → textContent) : jamais d'innerHTML
   avec des données ; les schémas SVG sont affichés par <img> (document autonome, aucun script).
   ========================================================================== */
(() => {
'use strict';

/* ------------------------------------------------------------------ administration commune (socle/socle.js) */
window.SOCLE = {
  appli: 'kompendo',
  accueil: '#/',
  marque: (grand) => `<span class="marque marque-kompendo${grand ? ' marque-lg' : ''}"><img class="logo-s" src="/logo-sombre.svg" alt="" width="${grand ? 44 : 28}" height="${grand ? 44 : 28}"><img class="logo-c" src="/logo-clair.svg" alt="" width="${grand ? 44 : 28}" height="${grand ? 44 : 28}"><span class="product">kompendo</span></span>`,
  get fonctions() {
    return [['dossier', 'cnx.f_dossier'], ['history', 'cnx.f_historique'], ['schema', 'cnx.f_schemas'], ['eye', 'cnx.f_lecture_seule']]
      .map(([i, k]) => `<svg class="ico" aria-hidden="true"><use href="#i-${i}"/></svg>${esc(t(k))}`);
  },
};
/* À propos en dernier dans le groupe Administration */
if (!SOCLE_MENU.some(m => m.route === 'about')) SOCLE_MENU.push({ route: 'about', cle: 'adm.apropos', ico: 'm_apropos', role: 'reader' });

/* ------------------------------------------------------------------ état */
const K = { moi: null, types: null, vue: null, seq: 0, dernierTableau: null, catalogue: null, inchange: null };
const PLATEFORMES = ['vmware', 'proxmox', 'hyperv', 'xcpng', 'kvm', 'linux', 'bmc', 'reseau', 'stockage', 'autre'];
const ICONE_PLATEFORME = { vmware: 'vmware', proxmox: 'proxmox', hyperv: 'hyperv', xcpng: 'xcpng', kvm: 'kvm', linux: 'linux', bmc: 'bmc', reseau: 'switch', stockage: 'stockage', autre: 'autre', import: 'upload' };
const ORDRE_OBJETS = ['site', 'cluster', 'hote', 'serveur', 'bmc', 'vm', 'conteneur', 'datastore', 'reseau', 'commutateur_virtuel', 'interface', 'switch', 'port_switch', 'vlan', 'baie', 'volume', 'disque'];
const ICONE_OBJET = { hote: 'o-hote', serveur: 'o-serveur', bmc: 'bmc', vm: 'o-vm', conteneur: 'o-conteneur', cluster: 'o-cluster', datastore: 'o-datastore', reseau: 'o-reseau', commutateur_virtuel: 'o-commutateur', interface: 'o-interface', switch: 'switch', port_switch: 'o-port', vlan: 'o-vlan', baie: 'o-baie', volume: 'o-volume', disque: 'o-disque', site: 'o-site', cible: 'target' };
const NATURES = ['premiere_collecte', 'ajout', 'modification', 'disparition', 'reapparition', 'lien_ajout', 'lien_retrait'];
const ICONE_NATURE = { premiere_collecte: 'premiere', ajout: 'plus-cercle', modification: 'modif', disparition: 'moins-cercle', reapparition: 'retour', lien_ajout: 'lien-plus', lien_retrait: 'lien-moins' };
const VUES = ['reseau', 'physique', 'virtuel', 'vlans'];
const ICONE_VUE = { reseau: 'carte', physique: 'switch', virtuel: 'o-vm', vlans: 'o-vlan', voisinage: 'link' };
const CABLABLES = ['interface', 'port_switch'];
const PERIODES = ['1', '7', '30', '90', ''];
const AUTH_SNMP = ['sha256', 'sha384', 'sha512', 'sha224', 'sha', 'md5'];
const PAGE = 50;

/* ------------------------------------------------------------------ DOM */
const SVGNS = 'http://www.w3.org/2000/svg';
const PROPS = new Set(['value', 'checked', 'selected', 'disabled', 'hidden', 'type', 'name', 'min', 'max', 'step', 'title', 'rows', 'htmlFor', 'id', 'required', 'readOnly', 'multiple', 'accept', 'maxLength', 'tabIndex', 'open', 'alt', 'src', 'draggable']);
function attrs(el, a) {
  if (!a) return;
  for (const [k, v] of Object.entries(a)) {
    if (v === null || v === undefined || v === false) continue;
    if (k.startsWith('on') && typeof v === 'function') el.addEventListener(k.slice(2), v);
    else if (k === 'dataset') Object.assign(el.dataset, v);
    else if (k === 'class') el.setAttribute('class', v);
    else if (PROPS.has(k) && !(el instanceof SVGElement)) el[k] = v;
    else el.setAttribute(k, v === true ? '' : String(v));
  }
}
function ajouter(el, ...kids) {
  for (const k of kids) {
    if (k === null || k === undefined || k === false || k === true) continue;
    if (Array.isArray(k)) ajouter(el, ...k);
    else if (k instanceof Node) el.appendChild(k);
    else el.appendChild(document.createTextNode(String(k)));
  }
}
function h(tag, a, ...kids) { const el = document.createElement(tag); attrs(el, a); ajouter(el, kids); return el; }
function s(tag, a, ...kids) { const el = document.createElementNS(SVGNS, tag); attrs(el, a); ajouter(el, kids); return el; }
function put(el, ...kids) { el.replaceChildren(); ajouter(el, kids); return el; }
function ic(nom, cls = '') {
  const e = document.createElementNS(SVGNS, 'svg');
  e.setAttribute('class', 'ico' + (cls ? ' ' + cls : ''));
  e.setAttribute('aria-hidden', 'true');
  const u = document.createElementNS(SVGNS, 'use');
  u.setAttribute('href', '#i-' + nom);
  e.appendChild(u);
  return e;
}
function bouton(lib, { ico = null, cls = '', onclick = null, type = 'button', titre = null, disabled = false } = {}) {
  return h('button', { class: 'btn' + (cls ? ' ' + cls : ''), type, onclick, title: titre, disabled }, ico ? ic(ico) : null, lib);
}
function carte(titre, icone, corps, { actions = null, flush = false, cls = '' } = {}) {
  return h('section', { class: 'card' + (cls ? ' ' + cls : '') },
    h('div', { class: 'card-head' }, icone ? ic(icone) : null, h('h2', { class: 'card-title' }, titre), actions ? h('div', { class: 'card-actions' }, actions) : null),
    h('div', { class: 'card-body' + (flush ? ' flush' : '') }, corps));
}
function entete(titre, sous = null, actions = null) {
  return h('div', { class: 'ph' }, h('div', { class: 'ph-txt' }, h('h1', null, titre), sous ? h('div', { class: 'sub' }, sous) : null),
    actions ? h('div', { class: 'ph-actions' }, actions) : null);
}
function vide(txt, ico = 'info') { return h('div', { class: 'vide-bloc' }, ic(ico), h('span', null, txt)); }
function videGrand(ico, titre, texte, action = null) { return h('div', { class: 'vide-grand' }, ic(ico), h('h2', null, titre), h('p', null, texte), action); }
function chargement() { return h('div', { class: 'chargement' }, h('span', { class: 'roue' }), t('commun.chargement')); }
function blocErreur(e) { return h('div', { class: 'erreur-carte', role: 'alert' }, ic('alert'), h('span', null, e && e.message ? e.message : String(e))); }
function champ(lib, entree, aide = null, { id = null } = {}) {
  const i = id || entree.id || ('c-' + Math.random().toString(36).slice(2, 9));
  entree.id = i;
  const a = aide ? h('div', { class: 'aide', id: i + '-aide' }, aide) : null;
  if (a) entree.setAttribute('aria-describedby', i + '-aide');
  return h('div', { class: 'champ' }, h('label', { for: i }, lib), entree, a);
}
function entree(a = {}) { return h('input', Object.assign({ class: 'input', type: 'text', autocomplete: 'off', spellcheck: 'false' }, a)); }
function choix(options, valeur, a = {}) {
  const e = h('select', Object.assign({ class: 'input' }, a));
  for (const [v, lib] of options) e.appendChild(h('option', { value: String(v), selected: String(v) === String(valeur) }, lib));
  return e;
}
function caseACocher(lib, coche, a = {}) {
  const i = h('input', Object.assign({ type: 'checkbox', checked: !!coche }, a));
  return { el: h('label', { class: 'case' }, i, h('span', null, lib)), input: i };
}
function mono(txt, cls = '') { return h('span', { class: 'mono' + (cls ? ' ' + cls : '') }, txt); }
function aCle(k) { return Object.prototype.hasOwnProperty.call(I18N.fr, k) && Object.prototype.hasOwnProperty.call(I18N.en, k); }
const estAdmin = () => aLeRole('admin');
const estOperateur = () => aLeRole('operator');
const groupes2 = v => String(v || '').toUpperCase().replace(/(.{2})(?=.)/g, '$1:');
const somme = o => Object.values(o || {}).reduce((a, b) => a + (Number(b) || 0), 0);
const maintenantS = () => Date.now() / 1000;

/* ------------------------------------------------------------------ libellés */
function libPlateforme(p) { return aCle('plat.' + p) ? t('plat.' + p) : String(p || '—'); }
function libType(ty) {
  if (aCle('type.' + ty)) return t('type.' + ty);
  const x = K.types && K.types.types.find(y => y.id === ty);
  return x ? x.libelle : String(ty || '—');
}
function libPlateType(c) {
  const p = libPlateforme(c.plateforme), ty = libType(c.type);
  return p === ty ? p : `${p} · ${ty}`;
}
function libObjet(ty) {
  if (ty === 'cible') return t('chg.cible');
  const x = K.types && K.types.objets && K.types.objets[ty];
  return x ? (x[LANGUE] || x.fr) : String(ty || '—');
}
function libLien(ty) {
  const x = K.types && K.types.liens && K.types.liens[ty];
  return x ? (x[LANGUE] || x.fr) : String(ty || '—');
}
function icPlateforme(p, cls = '') { return h('span', { class: 'plat-mini' + (cls ? ' ' + cls : ''), title: libPlateforme(p) }, ic(ICONE_PLATEFORME[p] || 'autre')); }
function icObjet(ty) { return h('span', { class: 'obj-ico', title: libObjet(ty) }, ic(ICONE_OBJET[ty] || 'autre')); }
function libNature(n) { return t('nat.' + (NATURES.includes(n) ? n : 'modification')); }
function pastilleNature(n) {
  const v = NATURES.includes(n) ? n : 'modification';
  return h('span', { class: 'pill nat nat-' + v }, ic(ICONE_NATURE[v]), libNature(v));
}
function pastilleOrigine(o) {
  const v = ['collecte', 'deduit', 'manuel'].includes(o) ? o : 'collecte';
  return h('span', { class: 'pill orig orig-' + v }, t('orig.' + v));
}
function pastillePresence(o) {
  return o.present ? h('span', { class: 'pill pill-ok' }, ic('check'), t('ob.present'))
    : h('span', { class: 'pill pill-warn', title: o.disparu_le ? t('ob.disparu_le', { d: fmtDateHeure(o.disparu_le) }) : null }, ic('moins-cercle'), t('ob.disparu'));
}
function pastilleCible(c) {
  if (c.etat === 'ok') return h('span', { class: 'pill pill-ok' }, ic('check'), t(c.type === 'import' ? 'cible.e_importe' : 'cible.e_ok'));
  if (c.etat === 'erreur') return h('span', { class: 'pill pill-danger' }, ic('alert'), t('cible.e_erreur'));
  return h('span', { class: 'pill' }, ic('clock'), t('cible.e_jamais'));
}
function pastilleCollecte(x) {
  if (x.etat === 'ok') return h('span', { class: 'pill pill-ok' }, ic('check'), t('colt.e_ok'));
  if (x.etat === 'erreur') return h('span', { class: 'pill pill-danger' }, ic('alert'), t('colt.e_erreur'));
  return h('span', { class: 'pill pill-info' }, ic('refresh', 'tourne'), t('colt.e_en_cours'));
}
function libDeclencheur(d) { return aCle('decl.' + d) ? t('decl.' + d) : String(d || '—'); }
/* message d'une clé d'erreur des moteurs (connecteur.<type>.<cas>, collecte.*, import.*, kl.*) */
function libErreur(cle) {
  if (!cle) return '';
  const p = String(cle).split('.');
  const essais = ['err.' + cle];
  if (p[0] === 'connecteur' && p.length >= 3) essais.push('err.connecteur.' + p[p.length - 1]);
  essais.push('err.' + p[0]);
  for (const k of essais) if (aCle(k)) return t(k);
  return t('err.inconnue');
}
function libAttribut(k) { return aCle('attr.' + k) ? t('attr.' + k) : k; }
function libDuree(a, b) {
  if (!a || !b) return '—';
  const sec = Math.max(0, b - a);
  if (sec < 1) return t('unite.ms', { n: nf(Math.round(sec * 1000)) });
  if (sec < 60) return t('unite.s', { n: sec.toLocaleString(LOCALE, { maximumFractionDigits: 1 }) });
  return t('unite.min_s', { m: nf(Math.floor(sec / 60)), s: nf(Math.round(sec % 60)) });
}

/* ------------------------------------------------------------------ valeurs d'attributs (données des équipements) */
function valeurUnite(k, v) {
  if (typeof v !== 'number') return null;
  if (/_octets$/.test(k)) return octets(v);
  if (/_mio$/.test(k)) return octets(v * 1048576);
  if (/_gio$/.test(k)) return octets(v * 1073741824);
  if (/_mbps$/.test(k)) return v >= 1000 ? t('unite.gbps', { n: (v / 1000).toLocaleString(LOCALE, { maximumFractionDigits: 1 }) }) : t('unite.mbps', { n: nf(v) });
  if (/_pct$/.test(k)) return `${v.toLocaleString(LOCALE, { maximumFractionDigits: 1 })} %`;
  return null;
}
/* valeur écrite par un connecteur (« groupe de ports », « haut »…) dans la langue de l'interface ; toute autre valeur
   (nom, description, modèle) vient de l'équipement et reste telle quelle */
const CLES_CONNECTEUR = ['type', 'mode', 'etat', 'etat_lien', 'alimentation'];
function valeurConnecteur(k, v) {
  return CLES_CONNECTEUR.includes(k) && typeof v === 'string' && Object.prototype.hasOwnProperty.call(I18N.fr, 'ev.' + v) ? t('ev.' + v) : v;
}
function texteValeur(v) {
  if (v === null || v === undefined) return t('val.absent');
  if (v === true) return t('val.vrai');
  if (v === false) return t('val.faux');
  if (typeof v === 'number') return v.toLocaleString(LOCALE);
  if (Array.isArray(v)) return v.length ? v.map(texteValeur).join(', ') : t('val.liste_vide');
  if (typeof v === 'object') return JSON.stringify(v);
  return v === '' ? t('val.vide') : String(v);
}
const estObjetSimple = v => v && typeof v === 'object' && !Array.isArray(v);
/* rendu lisible d'une valeur : listes en puces, listes d'objets en tableau, objets en liste de définitions */
function rendreValeur(k, v, niveau = 0) {
  if (v === null || v === undefined) return h('span', { class: 'val val-absent' }, t('val.absent'));
  const u = valeurUnite(k, v);
  if (u !== null) return h('span', { class: 'val', title: String(v) }, u);
  if (Array.isArray(v)) {
    if (!v.length) return h('span', { class: 'val val-absent' }, t('val.liste_vide'));
    if (v.every(estObjetSimple) && niveau < 2) return tableObjets(v, niveau + 1);
    return h('span', { class: 'puces' }, v.slice(0, 60).map(x => h('span', { class: 'puce mono' }, estObjetSimple(x) ? JSON.stringify(x) : texteValeur(x))),
      v.length > 60 ? h('span', { class: 'faible petit' }, t('val.et_plus', { n: nf(v.length - 60) })) : null);
  }
  if (estObjetSimple(v)) {
    if (niveau >= 2) return h('span', { class: 'val mono coupe' }, JSON.stringify(v));
    const cles = Object.keys(v);
    if (!cles.length) return h('span', { class: 'val val-absent' }, t('val.vide'));
    return h('dl', { class: 'champs champs-imbrique' }, cles.map(c => [h('dt', null, libAttribut(c)), h('dd', null, rendreValeur(c, v[c], niveau + 1))]));
  }
  if (typeof v === 'boolean') return h('span', { class: 'val' }, texteValeur(v));
  return h('span', { class: 'val' + (typeof v === 'string' && /^[0-9a-f:.\-/]{6,}$/i.test(v) ? ' mono' : '') }, texteValeur(valeurConnecteur(k, v)));
}
function tableObjets(liste, niveau) {
  const cols = [];
  for (const x of liste) for (const c of Object.keys(x)) if (!cols.includes(c)) cols.push(c);
  return h('div', { class: 'tbl-wrap tbl-imbrique' }, h('table', { class: 'tbl tbl-compact' },
    h('thead', null, h('tr', null, cols.map(c => h('th', { scope: 'col' }, libAttribut(c))))),
    h('tbody', null, liste.slice(0, 200).map(x => h('tr', null, cols.map(c => h('td', null, x[c] === undefined ? '' : rendreValeur(c, x[c], niveau))))))));
}
/* valeur courte (différences, résumés) : texte sur une ligne, coupé */
function valeurCourte(k, v) {
  if (v === null || v === undefined) return h('span', { class: 'val val-absent' }, t('val.absent'));
  const u = valeurUnite(k, v);
  if (u !== null) return h('span', { class: 'val' }, u);
  if (Array.isArray(v) && v.length && !v.some(estObjetSimple)) return h('span', { class: 'puces' }, v.slice(0, 12).map(x => h('span', { class: 'puce mono' }, texteValeur(x))), v.length > 12 ? h('span', { class: 'faible petit' }, t('val.et_plus', { n: nf(v.length - 12) })) : null);
  if (typeof v === 'object') return h('code', { class: 'val mono coupe diff-json' }, JSON.stringify(v));
  return h('span', { class: 'val mono' }, texteValeur(valeurConnecteur(k, v)));
}
/* résumé d'un objet pour la liste : adresses, modèle, série, capacité… */
function resumeObjet(o) {
  const a = o.attributs || {}, m = o.mesures || {};
  const morceaux = [];
  if (Array.isArray(a.ips) && a.ips.length) morceaux.push(a.ips.slice(0, 2).join(', ') + (a.ips.length > 2 ? ` +${a.ips.length - 2}` : ''));
  if (a.vcpu) morceaux.push(t('ob.r_vcpu', { n: nf(a.vcpu) }));
  if (a.memoire_mio) morceaux.push(octets(a.memoire_mio * 1048576));
  if (a.vitesse_mbps) morceaux.push(valeurUnite('vitesse_mbps', a.vitesse_mbps));
  if (a.vlan_id !== undefined) morceaux.push(t('ob.r_vlan', { n: a.vlan_id }));
  if (a.modele) morceaux.push(String(a.modele));
  if (a.serie) morceaux.push(t('ob.r_serie', { s: a.serie }));
  if (a.systeme && morceaux.length < 3) morceaux.push(String(a.systeme));
  if (a.capacite_octets) morceaux.push(octets(a.capacite_octets));
  if (a.alias && morceaux.length < 3) morceaux.push(String(a.alias));
  if (!morceaux.length && Array.isArray(a.macs) && a.macs.length) morceaux.push(a.macs[0]);
  const etat = valeurConnecteur('etat', m.etat || m.etat_lien || m.alimentation);
  return h('span', { class: 'resume' }, morceaux.slice(0, 4).join(' · ') || '—', etat ? h('span', { class: 'faible' }, ' · ', String(etat)) : null);
}

/* ------------------------------------------------------------------ routage */
function lireAncre() {
  const brut = (location.hash || '#/').replace(/^#\/?/, '');
  const [chemin, qs] = brut.split('?');
  return { nom: chemin.replace(/\/$/, ''), params: new URLSearchParams(qs || '') };
}
function ancre(nom, params = {}) {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== '' && v !== null && v !== undefined) q.set(k, v);
  const x = q.toString();
  return '#/' + nom + (x ? '?' + x : '');
}
function remplacerAncre(a) { history.replaceState(null, '', location.pathname + a); }
const ECRANS = {
  '': { fn: ecranTableau, titre: 'nav.tableau' },
  documents: { fn: ecranDossiers, titre: 'nav.dossiers' },
  document: { fn: ecranDossier, titre: 'nav.dossiers', nav: 'documents' },
  templates: { fn: ecranModeles, titre: 'nav.modeles' },
  template: { fn: ecranModele, titre: 'mod.titre', nav: 'templates' },
  objects: { fn: ecranObjets, titre: 'nav.inventaire' },
  object: { fn: ecranObjet, titre: 'ob.titre', nav: 'objects' },
  search: { fn: ecranRecherche, titre: 'rch.titre' },
  diagrams: { fn: ecranSchemas, titre: 'nav.schemas' },
  changes: { fn: ecranChangements, titre: 'nav.changements' },
  collections: { fn: ecranCollectes, titre: 'nav.collectes' },
  collection: { fn: ecranCollecte, titre: 'colt.titre', nav: 'collections' },
  cables: { fn: ecranCables, titre: 'nav.cablage' },
  targets: { fn: ecranCibles, titre: 'nav.cibles' },
  export: { fn: ecranExport, titre: 'nav.export' },
  settings: { fn: ecranReglages, titre: 'reg.titre', role: 'admin' },
  ports: { fn: ecranPorts, titre: 'adm.ports' },
};
function marquerNav(nom) {
  $$('.sidenav .nav-item').forEach(a => {
    const r = a.dataset.route;
    a.classList.toggle('active', r === nom);
    if (r === nom) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current');
  });
}
async function router() {
  if (document.body.classList.contains('mode-plein')) return;
  const { nom, params } = lireAncre();
  const main = $('#main');
  if (K.vue && K.vue.detruire) { try { K.vue.detruire(); } catch (e) { console.error(e); } }
  K.vue = null;
  const jeton = ++K.seq;
  fermerNavMobile();
  const socle = SOCLE_ECRANS[nom];
  const e = ECRANS[nom];
  if (!e && !socle) { remplacerAncre('#/'); return router(); }
  marquerNav(e && e.nav ? e.nav : nom);
  if ((e && e.role && !aLeRole(e.role)) || (socle && !aLeRole(socle.role))) { remplacerAncre('#/'); return router(); }
  if (nom !== 'search') { const q = $('#tb-q'); if (q && document.activeElement !== q) { q.value = ''; $('#tb-search').classList.remove('rempli'); } }
  if (!e) {                                             // écran du socle : (conteneur, ctx)
    const node = h('div', { class: 'page socle-page' });
    const ctrl = new AbortController();
    const nettoyages = [];
    let actif = true;
    put(main, node);
    document.title = t(socle.titre) + ' — kompendo';
    K.vue = { detruire() { actif = false; ctrl.abort(); nettoyages.forEach(fn => { try { fn(); } catch (x) { console.error(x); } }); } };
    socle.fn(node, {
      params, signal: ctrl.signal, actif: () => actif, surNettoyage: fn => nettoyages.push(fn),
      intervalle: (fn, ms) => { const id = setInterval(() => { if (actif && !document.hidden) fn(); }, ms); nettoyages.push(() => clearInterval(id)); },
    });
    window.scrollTo(0, 0);
    return;
  }
  const ctrl = new AbortController();
  put(main, h('div', { class: 'page' }, chargement()));
  try {
    const v = await e.fn(params, ctrl.signal);
    if (jeton !== K.seq) { ctrl.abort(); if (v && v.detruire) v.detruire(); return; }
    K.vue = { detruire() { ctrl.abort(); if (v.detruire) v.detruire(); } };
    put(main, v.node);
    document.title = (v.titre || t(e.titre)) + ' — kompendo';
    if (v.monte) v.monte();
    window.scrollTo(0, 0);
  } catch (ex) {
    if (jeton !== K.seq || estAnnulation(ex) || ex.status === 401) return;
    put(main, h('div', { class: 'page' }, entete(t(e.titre)), blocErreur(ex)));
  }
}

/* ------------------------------------------------------------------ onglets ARIA (onglet gardé dans l'ancre) */
function onglets(prefixe, liste, actif, surChoix) {
  const barre = h('div', { class: 'k-onglets', role: 'tablist', 'aria-label': t('commun.onglets') });
  const panneaux = {};
  const boutons = liste.map(([id, lib, ico, n]) => {
    const b = h('button', { type: 'button', role: 'tab', id: `${prefixe}-t-${id}`, 'aria-controls': `${prefixe}-p-${id}`, 'aria-selected': String(id === actif), tabIndex: id === actif ? 0 : -1, dataset: { onglet: id } },
      ico ? ic(ico) : null, lib, n !== undefined && n !== null ? h('span', { class: 'onglet-n' }, nf(n)) : null);
    panneaux[id] = h('div', { role: 'tabpanel', id: `${prefixe}-p-${id}`, 'aria-labelledby': `${prefixe}-t-${id}`, hidden: id !== actif, tabIndex: 0, class: 'k-panneau' });
    return b;
  });
  ajouter(barre, boutons);
  function choisir(id, focus) {
    boutons.forEach(b => { const on = b.dataset.onglet === id; b.setAttribute('aria-selected', String(on)); b.tabIndex = on ? 0 : -1; if (on && focus) b.focus(); });
    Object.entries(panneaux).forEach(([k, p]) => { p.hidden = k !== id; });
    surChoix(id);
  }
  barre.addEventListener('click', ev => { const b = ev.target.closest('[role=tab]'); if (b) choisir(b.dataset.onglet, false); });
  barre.addEventListener('keydown', ev => {
    const i = boutons.findIndex(b => b === document.activeElement);
    if (i < 0) return;
    let j = null;
    if (ev.key === 'ArrowRight') j = (i + 1) % boutons.length;
    else if (ev.key === 'ArrowLeft') j = (i - 1 + boutons.length) % boutons.length;
    else if (ev.key === 'Home') j = 0;
    else if (ev.key === 'End') j = boutons.length - 1;
    if (j !== null) { ev.preventDefault(); choisir(boutons[j].dataset.onglet, true); }
  });
  return { barre, panneaux, choisir };
}
/* filtre segmenté : liens dans l'ancre */
function segments(liste, actif, vers, aria) {
  return h('div', { class: 'seg', role: 'group', 'aria-label': aria || null }, liste.map(([v, lib, n]) => h('a', { class: 'seg-a' + (String(v) === String(actif) ? ' on' : ''), href: vers(v), 'aria-current': String(v) === String(actif) ? 'true' : null },
    lib, n !== undefined && n !== null ? h('span', { class: 'seg-n' }, nf(n)) : null)));
}

/* ------------------------------------------------------------------ fenêtres, envois, téléchargements */
function fenetre(titre, { large = false } = {}) { return dialogue({ titre, large }); }
function erreurForm() { return h('div', { class: 'form-erreur', role: 'alert' }); }
async function envoyer(btn, zoneErr, fn) {
  zoneErr.textContent = '';
  btn.disabled = true;
  try { return await fn(); }
  catch (e) { if (!estAnnulation(e)) zoneErr.textContent = e.message; return undefined; }
  finally { btn.disabled = false; }
}
function telechargerBlob(blob, nom) {
  const url = URL.createObjectURL(blob);
  const a = h('a', { href: url, download: nom, class: 'hors-ecran' });
  document.body.appendChild(a);
  a.click();
  setTimeout(() => { URL.revokeObjectURL(url); a.remove(); }, 1000);
}
function nomFichier(r, defaut) {
  const m = /filename="([^"]+)"/.exec(r.headers.get('content-disposition') || '');
  return m ? m[1] : defaut;
}
async function telecharger(btn, url, defaut) {
  btn.disabled = true;
  try {
    const r = await api(url, { brut: true });
    telechargerBlob(await r.blob(), nomFichier(r, defaut));
    toast(t('commun.telecharge', { f: nomFichier(r, defaut) }));
  } catch (e) { toast(e.message, true); } finally { btn.disabled = false; }
}
function ligneCliquable(href, cellules, cls = '') {
  const tr = h('tr', { class: 'clic' + (cls ? ' ' + cls : '') }, cellules);
  tr.addEventListener('click', ev => { if (!ev.target.closest('a, button, input, select, label, summary')) location.hash = href; });
  return tr;
}
function enTeteTri(colonnes, triActif, aller) {
  return h('thead', null, h('tr', null, colonnes.map(([lib, tri, cls]) => {
    if (!tri) return h('th', { scope: 'col', class: cls || null }, lib);
    const on = triActif === tri;
    return h('th', { scope: 'col', class: 'tri' + (cls ? ' ' + cls : ''), 'aria-sort': on ? (tri === 'vu' ? 'descending' : 'ascending') : 'none' },
      h('button', { type: 'button', class: 'tri-btn', onclick: () => aller({ tri: tri === 'nom' ? '' : tri, page: '' }) }, lib, on ? h('span', { class: 'sens', 'aria-hidden': 'true' }, tri === 'vu' ? '▼' : '▲') : null));
  })));
}
function pagination(total, page, aller) {
  const pages = Math.max(1, Math.ceil(total / PAGE));
  return h('div', { class: 'pagination' },
    h('span', { class: 'faible' }, total ? t('liste.plage', { a: nf(page * PAGE + 1), b: nf(Math.min(total, (page + 1) * PAGE)), n: nf(total) }) : ''),
    h('span', { class: 'spacer' }),
    bouton(t('commun.precedent'), { ico: 'chev-l', cls: 'btn-sm btn-ghost', disabled: page <= 0, onclick: () => aller({ page: page - 1 || '' }) }),
    h('span', { class: 'page-n' }, t('liste.page', { p: nf(page + 1), n: nf(pages) })),
    bouton(t('commun.suivant'), { cls: 'btn-sm btn-ghost', disabled: page + 1 >= pages, onclick: () => aller({ page: page + 1 }) }));
}
function champRecherche(id, valeur, lib, surEntree) {
  const i = entree({ type: 'search', value: valeur, 'aria-label': lib, class: 'input input-rech', id, maxLength: 200 });
  const groupe = h('div', { class: 'rech-groupe' + (valeur ? ' rempli' : '') }, ic('search'), i, h('label', { class: 'indice', for: id }, lib));
  i.addEventListener('keydown', ev => { if (ev.key === 'Enter') { ev.preventDefault(); surEntree(i.value.trim()); } });
  i.addEventListener('input', () => groupe.classList.toggle('rempli', !!i.value));
  return { el: groupe, input: i };
}
function lienObjet(id, nom, type, present = 1) {
  if (!id) return h('span', { class: 'obj-lien' }, type ? icObjet(type) : null, h('span', null, nom || '—'));
  return h('a', { class: 'obj-lien' + (present === 0 ? ' disparu' : ''), href: ancre('object', { id }) }, type ? icObjet(type) : null, h('span', null, nom || '—'));
}
function dateCellule(v) {
  return h('span', { class: 'nowrap', title: fmtDateHeure(v) }, relatif(v));
}

/* ------------------------------------------------------------------ données partagées (cache) */
async function types() {
  if (!K.types) K.types = await api('/api/v1/types');
  return K.types;
}
function themeSchema() { return document.documentElement.getAttribute('data-theme') === 'clair' ? 'clair' : 'sombre'; }
function urlSchema(vue, extra = {}) {
  const q = new URLSearchParams(Object.assign({ theme: themeSchema(), langue: LANGUE }, extra));
  return `/api/v1/diagrams/${encodeURIComponent(vue)}?${q.toString()}`;
}

/* ------------------------------------------------------------------ visionneuse de schéma : zoom, déplacement, ajustement
   Le SVG (document autonome produit par le serveur) est affiché par <img> : aucun script, aucune injection. La position
   et l'échelle passent par des propriétés CSS (--tx, --ty, --s). Clavier : + / − / 0 (ajuster) / 1 (taille réelle) /
   flèches (déplacer) quand la zone a le focus ; molette = zoom autour du pointeur ; glisser = déplacer. */
function visionneuse(vue, { objet = null, hauteur = '' } = {}) {
  const etat = { s: 1, tx: 0, ty: 0, w: 0, h: 0, glisse: null, pret: false };
  const img = h('img', { class: 'sch-img', alt: t('sch.alt_' + vue), draggable: false });
  const attente = h('div', { class: 'sch-attente' }, chargement());
  const erreur = h('div', { class: 'sch-erreur', hidden: true });
  const zone = h('div', { class: 'sch-zone' + (hauteur ? ' ' + hauteur : ''), tabIndex: 0, role: 'group', 'aria-label': t('sch.zone_aria', { v: t('sch.v_' + vue) }) }, h('div', { class: 'sch-toile' }, img), attente, erreur);
  const niveau = h('span', { class: 'sch-niveau mono', 'aria-live': 'polite' }, '100 %');
  const extra = objet ? { objet } : {};
  const bDl = bouton(t('sch.telecharger'), { ico: 'download', cls: 'btn-sm', onclick: ev => telecharger(ev.currentTarget, urlSchema(vue, Object.assign({ telecharger: 1 }, extra)), `kompendo-${vue}.svg`) });
  const outils = h('div', { class: 'sch-outils', role: 'toolbar', 'aria-label': t('sch.outils') },
    h('button', { type: 'button', class: 'btn btn-sm btn-ghost btn-ico', title: t('sch.zoom_moins'), 'aria-label': t('sch.zoom_moins'), onclick: () => zoomer(1 / 1.25) }, ic('moins')),
    niveau,
    h('button', { type: 'button', class: 'btn btn-sm btn-ghost btn-ico', title: t('sch.zoom_plus'), 'aria-label': t('sch.zoom_plus'), onclick: () => zoomer(1.25) }, ic('plus')),
    bouton(t('sch.ajuster'), { ico: 'ajuster', cls: 'btn-sm btn-ghost', onclick: () => ajuster() }),
    bouton(t('sch.taille_reelle'), { ico: 'taille', cls: 'btn-sm btn-ghost', onclick: () => echelle(1) }),
    h('span', { class: 'spacer' }), h('span', { class: 'faible petit sch-aide' }, t('sch.aide')), bDl);
  const el = h('div', { class: 'sch' }, outils, zone);
  function appliquer() {
    zone.style.setProperty('--tx', `${etat.tx}px`);
    zone.style.setProperty('--ty', `${etat.ty}px`);
    zone.style.setProperty('--s', String(etat.s));
    niveau.textContent = `${Math.round(etat.s * 100)} %`;
  }
  function borner() {
    const vw = zone.clientWidth, vh = zone.clientHeight, w = etat.w * etat.s, hh = etat.h * etat.s, m = 60;
    etat.tx = w <= vw ? (vw - w) / 2 : Math.min(m, Math.max(vw - w - m, etat.tx));
    etat.ty = hh <= vh ? Math.max(16, (vh - hh) / 2) : Math.min(m, Math.max(vh - hh - m, etat.ty));
  }
  function echelle(nv, cx = zone.clientWidth / 2, cy = zone.clientHeight / 2) {
    nv = Math.max(0.1, Math.min(6, nv));
    const px = (cx - etat.tx) / etat.s, py = (cy - etat.ty) / etat.s;
    etat.s = nv;
    etat.tx = cx - px * nv; etat.ty = cy - py * nv;
    borner(); appliquer();
  }
  function zoomer(f, cx, cy) { echelle(etat.s * f, cx, cy); }
  function ajuster() {
    if (!etat.w) return;
    const vw = zone.clientWidth - 32, vh = zone.clientHeight - 32;
    etat.s = Math.max(0.1, Math.min(1.5, vw / etat.w, vh / etat.h));
    etat.tx = 0; etat.ty = 0;
    borner(); appliquer();
  }
  function vueInitiale() {
    ajuster();
    if (etat.s >= 0.7) return;
    etat.s = Math.max(etat.s, Math.min(1, (zone.clientWidth - 32) / etat.w));
    etat.tx = 0; etat.ty = 16;
    borner(); appliquer();
  }
  img.addEventListener('load', () => {
    const premier = !etat.pret;
    etat.w = img.naturalWidth || 800; etat.h = img.naturalHeight || 600;
    img.width = etat.w; img.height = etat.h;
    etat.pret = true;
    attente.hidden = true; erreur.hidden = true;
    if (premier) vueInitiale(); else { borner(); appliquer(); }
  });
  img.addEventListener('error', async () => {
    attente.hidden = true;
    erreur.hidden = false;
    let msg = t('sch.erreur');
    try { await api(img.src.replace(location.origin, '')); } catch (e) { if (!estAnnulation(e)) msg = e.message; }
    put(erreur, blocErreur(msg));
  });
  zone.addEventListener('wheel', ev => {
    if (!etat.pret) return;
    ev.preventDefault();
    const r = zone.getBoundingClientRect();
    zoomer(ev.deltaY < 0 ? 1.15 : 1 / 1.15, ev.clientX - r.left, ev.clientY - r.top);
  }, { passive: false });
  zone.addEventListener('pointerdown', ev => {
    if (!etat.pret || ev.button !== 0) return;
    etat.glisse = { x: ev.clientX, y: ev.clientY, tx: etat.tx, ty: etat.ty };
    zone.setPointerCapture(ev.pointerId);
    zone.classList.add('glisse');
  });
  zone.addEventListener('pointermove', ev => {
    if (!etat.glisse) return;
    etat.tx = etat.glisse.tx + ev.clientX - etat.glisse.x;
    etat.ty = etat.glisse.ty + ev.clientY - etat.glisse.y;
    borner(); appliquer();
  });
  const fin = () => { etat.glisse = null; zone.classList.remove('glisse'); };
  zone.addEventListener('pointerup', fin);
  zone.addEventListener('pointercancel', fin);
  zone.addEventListener('dblclick', ev => { const r = zone.getBoundingClientRect(); zoomer(1.6, ev.clientX - r.left, ev.clientY - r.top); });
  zone.addEventListener('keydown', ev => {
    if (!etat.pret) return;
    const pas = 60;
    const k = ev.key;
    if (k === '+' || k === '=') zoomer(1.25);
    else if (k === '-' || k === '_') zoomer(1 / 1.25);
    else if (k === '0') ajuster();
    else if (k === '1') echelle(1);
    else if (k === 'ArrowLeft') { etat.tx += pas; borner(); appliquer(); }
    else if (k === 'ArrowRight') { etat.tx -= pas; borner(); appliquer(); }
    else if (k === 'ArrowUp') { etat.ty += pas; borner(); appliquer(); }
    else if (k === 'ArrowDown') { etat.ty -= pas; borner(); appliquer(); }
    else return;
    ev.preventDefault();
  });
  function charger() { attente.hidden = false; erreur.hidden = true; img.src = urlSchema(vue, extra); }
  // le schéma suit le thème de l'interface : nouveau rendu côté serveur, zoom et position gardés
  const obs = new MutationObserver(() => { if (img.src && !img.src.includes('theme=' + themeSchema())) charger(); });
  obs.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
  const surRedim = () => { if (etat.pret) { borner(); appliquer(); } };
  window.addEventListener('resize', surRedim);
  appliquer();
  return { el, charger, ajuster, detruire: () => { obs.disconnect(); window.removeEventListener('resize', surRedim); } };
}

/* ================================================================== 1. Tableau de bord (#/) : dossiers d'abord, inventaire ensuite */
async function ecranTableau(params, signal) {
  const [d] = await Promise.all([api('/api/v1/dashboard', { signal }), types()]);
  K.dernierTableau = d;
  majCompteurs(d);
  const tot = d.totaux || {};
  const dos = d.dossiers || [], v30 = d.versions_30j || [];
  const koS = d.cibles.filter(c => c.etat === 'erreur'), koD = dos.filter(x => x.erreur);
  const actions = [];
  if (estOperateur() && d.cibles.some(c => c.type !== 'import')) actions.push(bouton(t('cible.collecter_tout'), { ico: 'play', cls: 'btn-ghost', onclick: ev => collecterTout(ev.currentTarget) }));
  if (estOperateur()) actions.push(h('a', { class: 'btn btn-primary', href: '#/documents?nouveau=1' }, ic('plus'), t('dos.nouveau')));
  const nV = v30.length >= 20 ? '20+' : nf(v30.length);
  const page = h('div', { class: 'page tableau' }, entete(t('nav.tableau'), t('db.resume_dossiers', { d: nf(dos.length), v: nV, o: nf(tot.objets || 0), c: nf(d.cibles.length) }), actions));

  // premiers pas : source → dossier → première version
  const aVersion = dos.some(x => x.versions > 0);
  if (!d.cibles.length || !dos.length || !aVersion) {
    const etape = (fait, n, titre, texte, action) => h('li', { class: 'pp-etape' + (fait ? ' fait' : '') }, h('span', { class: 'pp-n', 'aria-hidden': 'true' }, fait ? ic('check') : String(n)),
      h('span', { class: 'pp-txt' }, h('b', null, titre), h('span', { class: 'faible' }, texte), fait ? h('span', { class: 'sr-only' }, t('db.pp_fait')) : null), fait ? null : action);
    page.append(carte(t('db.pp_titre'), 'info', h('ol', { class: 'premiers-pas' },
      etape(d.cibles.length > 0, 1, t('db.pp_1'), t('db.pp_1_texte'), estAdmin() ? h('a', { class: 'btn btn-sm btn-primary', href: '#/targets?ajout=1' }, ic('plus'), t('cible.ajouter')) : null),
      etape(dos.length > 0, 2, t('db.pp_2'), t('db.pp_2_texte'), estOperateur() ? h('a', { class: 'btn btn-sm' + (d.cibles.length ? ' btn-primary' : ''), href: '#/documents?nouveau=1' }, ic('plus'), t('dos.nouveau')) : null),
      etape(aVersion, 3, t('db.pp_3'), t('db.pp_3_texte'), dos.length ? h('a', { class: 'btn btn-sm', href: ancre('document', { id: dos[0].id }) }, ic('dossier'), t('db.pp_ouvrir')) : null)), { cls: 'carte-pp' }));
  }

  // indicateurs
  const kpi = (cls, href, ico, lib, big, sous) => h('a', { class: 'kpi kpi-lien ' + cls, href }, h('div', { class: 'top' }, ic(ico), lib), h('div', { class: 'big' }, big), h('div', { class: 'sub' }, sous));
  const actifs = dos.filter(x => x.actif);
  const prochain = actifs.filter(x => x.prochaine && MODES_ECHEANCE.includes((x.planification || {}).mode)).sort((a, b) => a.prochaine - b.prochaine)[0];
  const auto = actifs.filter(x => (x.planification || {}).mode === 'changement').length;
  const derV = v30[0];
  const kProch = prochain ? kpi('kpi-proch', ancre('document', { id: prochain.id }), 'horloge-cal', t('db.k_prochaine'), relatif(prochain.prochaine), t('db.k_prochaine_sub', { d: prochain.nom, h: fmtDateHeure(prochain.prochaine) }))
    : kpi('kpi-proch', '#/documents', 'horloge-cal', t('db.k_prochaine'), auto ? t('db.k_auto') : '—', auto ? t('db.k_auto_sub', { n: nf(auto) }) : t('db.k_aucune_echeance'));
  page.append(h('div', { class: 'kpi-row kpi-db' },
    kpi('kpi-dossiers' + (koD.length ? ' kpi-ko' : ''), '#/documents', 'dossier', t('db.k_dossiers'), nf(dos.length), koD.length ? h('span', { class: 'danger-txt' }, h('b', null, t('db.k_dossiers_ko', { n: nf(koD.length) }))) : t('db.k_dossiers_ok', { n: nf(actifs.length) })),
    kpi('kpi-versions', '#/documents', 'history', t('db.k_versions'), nV, derV ? t('db.k_versions_der', { d: derV.nom, r: relatif(derV.date) }) : t('db.k_versions_aucune')),
    kProch,
    kpi('kpi-objets' + (koS.length ? ' kpi-ko' : ''), '#/objects', 'inventaire', t('db.k_inventaire'), nf(tot.objets || 0), koS.length ? h('span', { class: 'danger-txt' }, h('b', null, t('db.k_sources_ko', { n: nf(koS.length), c: nf(d.cibles.length) }))) : t('db.k_sources', { c: nf(d.cibles.length) }))));

  // dossiers | à regarder + sauvegarde
  const tblDos = dos.length ? h('div', { class: 'tbl-wrap' }, h('table', { class: 'tbl tbl-db-dossiers' }, h('caption', { class: 'sr-only' }, t('nav.dossiers')),
    h('thead', null, h('tr', null, [t('dos.c_dossier'), t('dos.c_derniere'), t('col.etat')].map(x => h('th', { scope: 'col' }, x)), h('th', { scope: 'col' }, h('span', { class: 'sr-only' }, t('col.actions'))))),
    h('tbody', null, [...dos].sort((a, b) => (!!b.erreur - !!a.erreur) || ((b.derniere || {}).date || 0) - ((a.derniere || {}).date || 0)).map(x => ligneCliquable(ancre('document', { id: x.id }), [
      h('td', { class: 'td-nom' }, h('a', { class: 'obj-lien', href: ancre('document', { id: x.id }) }, ic('dossier', 'ico-ka'), h('span', null, x.nom)), h('div', { class: 'faible petit' }, libPlanif(x.planification))),
      h('td', null, x.derniere ? [h('span', { class: 'nowrap' }, h('b', null, t('dos.v_n', { n: nf(x.derniere.numero) })), ' ', h('span', { class: 'faible petit', title: fmtDateHeure(x.derniere.date) }, relatif(x.derniere.date))), h('div', { class: 'evt-res' }, resumeVersion(x.derniere.resume))] : h('span', { class: 'faible' }, t('dos.aucune_version'))),
      h('td', null, pastilleDossier(x)),
      h('td', { class: 'td-actions' }, x.derniere ? boutonsFichiers(x.id, x.derniere.numero) : null)], x.actif ? '' : 'inactive'))))) :
    vide(t('db.aucun_dossier'), 'dossier');
  const pbs = d.problemes || [];
  const listePb = (koD.length || pbs.length) ? h('ul', { class: 'problemes' },
    koD.map(x => h('li', { class: 'pb pb-danger' }, ic('alert'), h('span', null, h('a', { href: ancre('document', { id: x.id }) }, x.nom), ' — ', t('db.pb_dossier'), h('div', { class: 'petit mono coupe' }, x.erreur)))),
    pbs.map(p => h('li', { class: 'pb pb-' + (p.niveau === 'danger' ? 'danger' : 'warn') }, ic('alert'), h('span', null, aCle('pb.' + p.code) ? t('pb.' + p.code, p.params || {}) : String(p.code))))) : vide(t('db.aucun_probleme'), 'check');
  const tuileSauv = h('div');
  tuileSauv.innerHTML = htmlTuileSauvegarde();                 // HTML du socle (libellés échappés)
  page.append(h('div', { class: 'grille grille-db' },
    carte(t('nav.dossiers'), 'dossier', tblDos, { flush: dos.length > 0, actions: h('a', { class: 'btn btn-sm', href: '#/documents' }, t('db.voir_tout')) }),
    h('div', { class: 'pile' }, carte(t('db.problemes'), 'alert', listePb, { cls: (koD.length || pbs.length) ? 'carte-pb' : '' }), tuileSauv.firstElementChild)));

  // dernières versions | prochaines régénérations
  const listeV = v30.length ? h('ul', { class: 'liste-evts' }, v30.slice(0, 8).map(v => h('li', null, ic('dossier', 'ico-ka'),
    h('span', { class: 'evt-txt' }, h('a', { href: ancre('document', { id: v.dossier_id }) }, t('db.version_de', { d: v.nom, n: nf(v.numero) })), h('span', { class: 'evt-res' }, resumeVersion(v.resume))),
    h('span', { class: 'faible petit nowrap evt-quand', title: fmtDateHeure(v.date) }, libDeclVersion(v.declencheur), h('br'), relatif(v.date))))) : vide(t('db.aucune_version_30j'), 'history');
  const ordreP = x => (!x.actif ? 4 : MODES_ECHEANCE.includes((x.planification || {}).mode) ? 1 : (x.planification || {}).mode === 'changement' ? 2 : 3);
  const listeP = dos.length ? h('ul', { class: 'liste-evts' }, [...dos].sort((a, b) => ordreP(a) - ordreP(b) || (a.prochaine || 0) - (b.prochaine || 0)).slice(0, 8).map(x => h('li', null, ic(ordreP(x) === 1 ? 'horloge-cal' : ordreP(x) === 2 ? 'refresh' : 'clock', 'ico-ka'),
    h('span', { class: 'evt-txt' }, h('a', { href: ancre('document', { id: x.id }) }, x.nom), h('span', { class: 'faible petit' }, libPlanif(x.planification))),
    h('span', { class: 'faible petit nowrap evt-quand' }, ordreP(x) === 1 && x.prochaine ? relatif(x.prochaine) : libProchaine(x))))) : vide(t('db.aucun_dossier'), 'dossier');
  page.append(h('div', { class: 'grille grille-db3' },
    carte(t('db.dernieres_versions'), 'history', listeV),
    carte(t('db.prochaines'), 'horloge-cal', listeP)));

  // changements récents de l'inventaire | sources
  const c7 = d.changements_7j || {}, n7 = somme(c7);
  const derniers = d.derniers_changements || [];
  const listeChg = derniers.length ? h('ul', { class: 'liste-evts' }, derniers.slice(0, 8).map(x => h('li', null,
    pastilleNature(x.nature),
    h('span', { class: 'evt-txt' }, lienObjet(x.objet_id, x.objet_nom, x.objet_type), h('span', { class: 'faible petit evt-res' }, resumeChangement(x))),
    h('span', { class: 'faible petit nowrap', title: fmtDateHeure(x.date) }, relatif(x.date))))) : vide(t('db.aucun_chg'), 'history');
  const natures = h('div', { class: 'natures-7j' }, h('span', { class: 'faible petit' }, t('db.sept_jours')), NATURES.filter(n => c7[n]).map(n => h('a', { class: 'nat-chip', href: ancre('changes', { nature: n, periode: 7 }) }, pastilleNature(n), h('b', null, nf(c7[n])))),
    n7 ? null : h('span', { class: 'faible petit' }, t('db.aucun_chg_7j')));
  const tblCibles = d.cibles.length ? h('div', { class: 'tbl-wrap' }, h('table', { class: 'tbl tbl-db-cibles' }, h('caption', { class: 'sr-only' }, t('db.cibles')),
    h('thead', null, h('tr', null, [t('col.cible'), t('col.etat'), t('col.derniere_collecte')].map(x => h('th', { scope: 'col' }, x)))),
    h('tbody', null, [...d.cibles].sort((a, b) => (b.etat === 'erreur') - (a.etat === 'erreur') || a.nom.localeCompare(b.nom)).map(c => ligneCliquable(ancre('objects', { cible: c.id }), [
      h('td', { class: 'td-nom' }, icPlateforme(c.plateforme), ' ', h('a', { href: ancre('objects', { cible: c.id }) }, c.nom), h('div', { class: 'faible petit' }, libPlateType(c))),
      h('td', null, pastilleCible(c), c.etat === 'erreur' ? h('div', { class: 'danger-txt petit', title: c.erreur || '' }, libErreur(c.erreur_cle)) : null),
      h('td', null, c.derniere_collecte ? dateCellule(c.derniere_collecte) : '—')]))))) : vide(t('db.aucune_cible'), 'target');
  page.append(h('div', { class: 'grille grille-db3' },
    carte(t('db.chg_inventaire'), 'inventaire', [listeChg, natures], { actions: h('a', { class: 'btn btn-sm', href: '#/changes' }, t('db.voir_tout')) }),
    carte(t('db.cibles'), 'target', tblCibles, { flush: d.cibles.length > 0, actions: h('a', { class: 'btn btn-sm', href: '#/targets' }, t('db.voir_cibles')) })));
  return { node: page, monte: () => remplirTuileSauvegarde($('[data-tuile-sauvegarde]', page), signal) };
}
async function collecterTout(btn) {
  btn.disabled = true;
  toast(t('cible.collecte_lancee'));
  try {
    const r = await api('/api/v1/run', { method: 'POST', body: {} });
    toast(t('cible.collecte_tout_ok', { ok: nf(r.ok), ko: nf(r.erreur), c: nf(r.en_cours) }), r.erreur ? true : false);
    rafraichirCompteurs(); router();
  } catch (e) { toast(e.message, true); } finally { btn.disabled = false; }
}
function majCompteurs(d) {
  if (!d) return;
  const tot = d.totaux || {};
  $('#nav-n-objets').textContent = tot.objets ? nf(tot.objets) : '';
  const cab = d.cables || {};
  const nc = (cab.deduit || 0) + (cab.manuel || 0);
  $('#nav-n-cables').textContent = nc ? nf(nc) : '';
  const n7 = somme(d.changements_7j);
  const chg = $('#nav-n-chg');
  chg.textContent = n7 ? nf(n7) : '';
  chg.title = n7 ? t('nav.chg_7j', { n: nf(n7) }) : '';
  const ko = d.cibles.filter(c => c.etat === 'erreur').length;
  const el = $('#nav-n-cibles');
  el.textContent = ko ? nf(ko) : '';
  el.title = ko ? t('nav.cibles_ko', { n: nf(ko) }) : '';
  const kd = (d.dossiers || []).filter(x => x.erreur).length;
  const nd = $('#nav-n-dossiers');
  if (nd) { nd.textContent = kd ? nf(kd) : ''; nd.title = kd ? t('nav.dossiers_ko', { n: nf(kd) }) : ''; }
  const pbs = (d.problemes || []).length + kd;
  const al = $('#tb-alerte');
  al.hidden = !pbs;
  $('#tb-alerte-n').textContent = pbs ? nf(pbs) : '';
  al.title = t('tb.alerte', { n: nf(pbs) });
  al.setAttribute('aria-label', t('tb.alerte', { n: nf(pbs) }));
}
async function rafraichirCompteurs() {
  try { const d = await api('/api/v1/dashboard'); K.dernierTableau = d; majCompteurs(d); } catch (e) { /* hors session : ignoré */ }
}

/* ------------------------------------------------------------------ changements : résumé et différences */
function resumeChangement(x) {
  const d = x.diff || {};
  switch (x.nature) {
    case 'premiere_collecte': return t('chg.r_premiere', { o: nf((d.objets || [])[1] || 0), l: nf((d.liens || [])[1] || 0) });
    case 'ajout': return t('chg.r_ajout', { n: nf(Object.keys(d).length) });
    case 'modification': {
      const cles = Object.keys(d);
      return t('chg.r_modif', { n: nf(cles.length), l: cles.slice(0, 3).map(libAttribut).join(', ') + (cles.length > 3 ? '…' : '') });
    }
    case 'disparition': return t('chg.r_disparition');
    case 'reapparition': return t('chg.r_reapparition');
    case 'lien_ajout': case 'lien_retrait':
      return t(x.nature === 'lien_ajout' ? 'chg.r_lien_ajout' : 'chg.r_lien_retrait', { l: libLien(d.lien), a: d.autre || '—' });
    default: return '';
  }
}
function aDesDetails(x) { return ['ajout', 'modification', 'premiere_collecte', 'lien_ajout', 'lien_retrait'].includes(x.nature) && Object.keys(x.diff || {}).length > 0; }
function blocDiff(x) {
  const d = x.diff || {};
  if (x.nature === 'lien_ajout' || x.nature === 'lien_retrait') {
    return h('div', { class: 'diff-lien' }, lienObjet(x.objet_id, x.objet_nom, x.objet_type), h('span', { class: 'pill pill-lien' }, ic(x.nature === 'lien_ajout' ? 'lien-plus' : 'lien-moins'), libLien(d.lien)),
      lienObjet(d.autre_id, d.autre, d.autre_type), pastilleOrigine(d.origine), h('span', { class: 'faible petit' }, t(x.nature === 'lien_ajout' ? 'chg.lien_vu' : 'chg.lien_plus_vu')));
  }
  if (x.nature === 'premiere_collecte') {
    return h('dl', { class: 'champs' }, h('dt', null, t('chg.objets_ranges')), h('dd', null, nf((d.objets || [])[1] || 0)), h('dt', null, t('chg.liens_ranges')), h('dd', null, nf((d.liens || [])[1] || 0)));
  }
  const ajout = x.nature === 'ajout';
  const cles = Object.keys(d).sort();
  return h('div', { class: 'tbl-wrap' }, h('table', { class: 'tbl tbl-diff' + (ajout ? ' tbl-diff-ajout' : '') },
    h('caption', { class: 'sr-only' }, t('chg.diff_titre', { o: x.objet_nom || '' })),
    h('thead', null, h('tr', null, h('th', { scope: 'col' }, t('chg.attribut')), ajout ? null : h('th', { scope: 'col' }, t('chg.avant')), ajout ? null : h('th', { scope: 'col', class: 'td-fl' }, h('span', { class: 'sr-only' }, t('chg.devient'))), h('th', { scope: 'col' }, t(ajout ? 'chg.valeur' : 'chg.apres')))),
    h('tbody', null, cles.map(k => {
      const [av, ap] = Array.isArray(d[k]) ? d[k] : [null, d[k]];
      return h('tr', null, h('td', { class: 'td-attr', title: k }, libAttribut(k)),
        ajout ? null : h('td', { class: 'td-avant' }, valeurCourte(k, av)), ajout ? null : h('td', { class: 'td-fl', 'aria-hidden': 'true' }, ic('fleche')), h('td', { class: 'td-apres' }, valeurCourte(k, ap)));
    }))));
}
/* tableau de changements avec lignes dépliables (différences) */
function tableChangements(liste, { avecCible = true, avecObjet = true } = {}) {
  const corps = h('tbody');
  for (const x of liste) {
    const det = aDesDetails(x);
    const ligneDet = det ? h('tr', { class: 'ligne-diff', hidden: true }, h('td', { colspan: String(4 + (avecCible ? 1 : 0) + (avecObjet ? 1 : 0)) }, h('div', { class: 'diff-zone' }))) : null;
    const btn = det ? h('button', { type: 'button', class: 'btn btn-sm btn-ghost btn-deplier', 'aria-expanded': 'false', title: t('chg.voir_diff'), 'aria-label': t('chg.voir_diff_de', { o: x.objet_nom || '' }) }, ic('chev-r')) : null;
    if (btn) btn.addEventListener('click', () => {
      const ouvert = btn.getAttribute('aria-expanded') === 'true';
      btn.setAttribute('aria-expanded', String(!ouvert));
      if (!ouvert && !ligneDet.firstChild.firstChild.firstChild) put(ligneDet.firstChild.firstChild, blocDiff(x));
      ligneDet.hidden = ouvert;
    });
    corps.append(h('tr', { class: 'ligne-chg' },
      h('td', { class: 'td-dep' }, btn),
      h('td', { class: 'nowrap' }, h('span', { title: relatif(x.date) }, fmtDateHeure(x.date))),
      h('td', null, pastilleNature(x.nature)),
      avecObjet ? h('td', { class: 'td-nom' }, x.objet_type === 'cible' ? h('span', { class: 'obj-lien' }, icObjet('cible'), h('span', null, x.objet_nom)) : lienObjet(x.objet_id, x.objet_nom, x.objet_type), h('div', { class: 'faible petit' }, libObjet(x.objet_type))) : null,
      avecCible ? h('td', null, x.cible ? h('a', { href: ancre('changes', { cible: x.cible_id }) }, x.cible) : h('span', { class: 'faible' }, t('chg.correlation'))) : null,
      h('td', { class: 'td-res' }, resumeChangement(x), x.auteur && x.auteur !== 'passerelle' ? h('div', { class: 'faible petit' }, t('chg.par', { a: x.auteur })) : null)));
    if (ligneDet) corps.append(ligneDet);
  }
  return h('div', { class: 'tbl-wrap' }, h('table', { class: 'tbl tbl-chg' }, h('caption', { class: 'sr-only' }, t('nav.changements')),
    h('thead', null, h('tr', null, h('th', { scope: 'col', class: 'td-dep' }, h('span', { class: 'sr-only' }, t('chg.diff'))), h('th', { scope: 'col' }, t('col.date')), h('th', { scope: 'col' }, t('col.nature')),
      avecObjet ? h('th', { scope: 'col' }, t('col.objet')) : null, avecCible ? h('th', { scope: 'col' }, t('col.cible')) : null, h('th', { scope: 'col' }, t('col.detail')))),
    corps));
}

/* ================================================================== 2. Inventaire (#/objects, #/object?id=) */
async function ecranObjets(params, signal) {
  const f = { type: params.get('type') || '', cible: params.get('cible') || '', etat: params.get('etat') || '', q: params.get('q') || '', tri: params.get('tri') || 'nom', page: Math.max(0, Number(params.get('page') || 0) || 0) };
  const present = f.etat === 'disparus' ? 0 : f.etat === 'tous' ? 2 : 1;
  const q = new URLSearchParams({ present, tri: f.tri, limite: PAGE, debut: f.page * PAGE });
  if (f.type) q.set('type', f.type);
  if (f.cible) q.set('cible', f.cible);
  if (f.q) q.set('q', f.q);
  const [liste, cibles, ty] = await Promise.all([api('/api/v1/objects?' + q.toString(), { signal }), api('/api/v1/targets', { signal }), types()]);
  const aller = chg => { const n = Object.assign({}, f, { page: '' }, chg); if (n.tri === 'nom') n.tri = ''; location.hash = ancre('objects', n); };
  const rech = champRecherche('ob-q', f.q, t('ob.filtre_nom'), v => aller({ q: v }));
  const typesConnus = Object.keys(ty.objets || {}).sort((a, b) => ORDRE_OBJETS.indexOf(a) - ORDRE_OBJETS.indexOf(b));
  const sType = choix([['', t('ob.tous_types')], ...typesConnus.map(x => [x, libObjet(x)])], f.type, { 'aria-label': t('col.type') });
  sType.addEventListener('change', () => aller({ type: sType.value }));
  const sCible = choix([['', t('ob.toutes_cibles')], ...cibles.map(c => [c.id, c.nom])], f.cible, { 'aria-label': t('col.cible') });
  sCible.addEventListener('change', () => aller({ cible: sCible.value }));
  const seg = segments([['', t('ob.presents')], ['disparus', t('ob.disparus')], ['tous', t('ob.tous')]], f.etat, v => ancre('objects', Object.assign({}, f, { etat: v, page: '', tri: f.tri === 'nom' ? '' : f.tri })), t('ob.presence'));
  const lignes = liste.elements.map(o => ligneCliquable(ancre('object', { id: o.id }), [
    h('td', { class: 'td-nom' }, lienObjet(o.id, o.nom, o.type, o.present), o.ref !== o.nom ? h('div', { class: 'faible petit mono coupe-ligne', title: o.ref }, o.ref) : null),
    h('td', { class: 'nowrap' }, libObjet(o.type)),
    h('td', { class: 'td-cible' }, icPlateforme(o.plateforme), ' ', h('a', { href: ancre('objects', Object.assign({}, f, { cible: o.cible_id, page: '' })) }, o.cible)),
    h('td', { class: 'td-resume' }, resumeObjet(o)),
    h('td', null, pastillePresence(o)),
    h('td', null, dateCellule(o.dernier_vu))], o.present ? '' : 'inactive'));
  const filtres = [f.type, f.cible, f.q].some(Boolean) || f.etat;
  const table = h('div', { class: 'tbl-wrap' }, h('table', { class: 'tbl tbl-objets' }, h('caption', { class: 'sr-only' }, t('nav.inventaire')),
    enTeteTri([[t('col.nom'), 'nom'], [t('col.type'), 'type'], [t('col.cible'), 'cible'], [t('col.resume'), null], [t('col.etat'), null], [t('col.dernier_vu'), 'vu']], f.tri, aller),
    h('tbody', null, lignes.length ? lignes : h('tr', null, h('td', { class: 'vide', colspan: '6' }, filtres ? t('ob.aucun_filtre') : t('ob.aucun'))))));
  const effacer = filtres ? h('a', { class: 'btn btn-sm btn-ghost', href: '#/objects' }, ic('x'), t('commun.effacer_filtres')) : null;
  const page = h('div', { class: 'page' }, entete(t('nav.inventaire'), t('ob.sous', { n: nf(liste.total) }), [h('a', { class: 'btn', href: ancre('export', { type: f.type }) }, ic('export'), t('nav.export'))]),
    h('section', { class: 'card' }, h('div', { class: 'card-body barre-filtres' }, h('div', { class: 'filtres' }, rech.el, sType, sCible, seg, effacer)),
      h('div', { class: 'card-body flush' }, table),
      liste.total > PAGE ? h('div', { class: 'card-body' }, pagination(liste.total, f.page, aller)) : null));
  return { node: page };
}

async function ecranObjet(params, signal) {
  const id = Number(params.get('id'));
  if (!Number.isInteger(id) || id < 1) throw new Error(t('ob.introuvable'));
  const [o] = await Promise.all([api('/api/v1/objects/' + id, { signal }), types()]);
  const ONGLETS = ['attributs', 'liens', 'historique', 'voisinage'];
  const actif = ONGLETS.includes(params.get('onglet')) ? params.get('onglet') : 'attributs';
  const nLiens = o.sortants.length + o.entrants.length;
  let vis = null;
  const ob = onglets('ob', [['attributs', t('ob.o_attributs'), 'layers', Object.keys(o.attributs).length], ['liens', t('ob.o_liens'), 'link', nLiens],
    ['historique', t('ob.o_historique'), 'history', o.changements.length], ['voisinage', t('ob.o_voisinage'), 'carte']], actif,
  x => { remplacerAncre(ancre('object', { id, onglet: x === 'attributs' ? '' : x })); if (x === 'voisinage' && vis) vis.charger(); });

  // attributs (inventaire, historisés) et mesures (valeurs qui bougent, non historisées)
  const cles = Object.keys(o.attributs).sort((a, b) => libAttribut(a).localeCompare(libAttribut(b)));
  const filtre = champRecherche('ob-f', '', t('ob.filtre_attributs'), () => {});
  const dlA = h('dl', { class: 'champs champs-attr' });
  const dessiner = () => {
    const qf = filtre.input.value.trim().toLowerCase();
    const l = cles.filter(k => !qf || k.toLowerCase().includes(qf) || libAttribut(k).toLowerCase().includes(qf) || texteValeur(o.attributs[k]).toLowerCase().includes(qf));
    put(dlA, l.length ? l.map(k => [h('dt', { title: k }, libAttribut(k)), h('dd', null, rendreValeur(k, o.attributs[k]))]) : h('dd', { class: 'faible' }, t('ob.aucun_attribut')));
  };
  filtre.input.addEventListener('input', dessiner); dessiner();
  const clesM = Object.keys(o.mesures);
  ajouter(ob.panneaux.attributs, h('div', { class: 'grille grille-fiche' },
    h('section', { class: 'card' }, h('div', { class: 'card-head' }, ic('layers'), h('h2', { class: 'card-title' }, t('ob.attributs')), h('div', { class: 'card-actions' }, filtre.el)),
      h('div', { class: 'card-body' }, h('p', { class: 'aide aide-haut' }, t('ob.attributs_aide')), dlA)),
    h('div', { class: 'pile' },
      carte(t('ob.mesures'), 'clock', [h('p', { class: 'aide aide-haut' }, t('ob.mesures_aide')), clesM.length ? h('dl', { class: 'champs' }, clesM.map(k => [h('dt', null, libAttribut(k)), h('dd', null, rendreValeur(k, o.mesures[k]))])) : vide(t('ob.aucune_mesure'))]),
      carte(t('ob.identite'), 'info', h('dl', { class: 'champs' },
        h('dt', null, t('ob.ref')), h('dd', null, h('code', { class: 'mono coupe' }, o.ref)),
        h('dt', null, t('col.cible')), h('dd', null, icPlateforme(o.plateforme), ' ', h('a', { href: ancre('objects', { cible: o.cible_id }) }, o.cible), h('div', { class: 'faible petit' }, libPlateforme(o.plateforme))),
        h('dt', null, t('ob.premier_vu')), h('dd', null, fmtDateHeure(o.premier_vu)),
        h('dt', null, t('col.dernier_vu')), h('dd', null, fmtDateHeure(o.dernier_vu), ' ', h('span', { class: 'faible' }, '(', relatif(o.dernier_vu), ')')),
        o.disparu_le ? [h('dt', null, t('ob.disparu_depuis')), h('dd', { class: 'warn-txt' }, fmtDateHeure(o.disparu_le))] : null)))));

  // liens
  const tableLiens = (liste, sens) => liste.length ? h('div', { class: 'tbl-wrap' }, h('table', { class: 'tbl tbl-liens' }, h('caption', { class: 'sr-only' }, t(sens === 'sortant' ? 'ob.liens_sortants' : 'ob.liens_entrants')),
    h('thead', null, h('tr', null, [t('col.relation'), t('col.objet'), t('col.origine'), t('col.detail')].map(x => h('th', { scope: 'col' }, x)))),
    h('tbody', null, liste.map(l => h('tr', { class: l.autre_present ? null : 'inactive' },
      h('td', { class: 'nowrap' }, h('span', { class: 'pill pill-lien' }, ic(sens === 'sortant' ? 'fleche' : 'fleche-g'), libLien(l.type))),
      h('td', { class: 'td-nom' }, lienObjet(l.autre_id, l.autre_nom, l.autre_type, l.autre_present), h('div', { class: 'faible petit' }, libObjet(l.autre_type))),
      h('td', null, pastilleOrigine(l.origine)),
      h('td', { class: 'td-res' }, detailLien(l))))))) : vide(t('ob.aucun_lien'), 'link');
  const cablable = CABLABLES.includes(o.type);
  const blocCables = cablable ? carte(t('ob.cables_declares'), 'cable', o.cables.length ? h('ul', { class: 'liste-evts' }, o.cables.map(c => {
    const autre = c.a_id === o.id ? c.b_id : c.a_id;
    const l = [...o.sortants, ...o.entrants].find(x => x.autre_id === autre);
    return h('li', null, ic('cable'), h('span', { class: 'evt-txt' }, l ? lienObjet(autre, l.autre_nom, l.autre_type) : h('a', { href: ancre('object', { id: autre }) }, t('ob.vers_port', { n: autre })), c.etiquette ? h('span', { class: 'puce mono' }, c.etiquette) : null,
      c.note ? h('div', { class: 'faible petit' }, c.note) : null), h('span', { class: 'faible petit' }, t('cab.declare_par', { a: c.auteur || '—', d: fmtDate(c.cree) })));
  })) : vide(t('ob.aucun_cable_declare'), 'cable'), { actions: estOperateur() ? bouton(t('cab.declarer'), { ico: 'plus', cls: 'btn-sm', onclick: () => dialogueCable({ id: o.id, nom: o.nom, type: o.type, cible: o.cible, ref: o.ref }) }) : null }) : null;
  ajouter(ob.panneaux.liens, carte(t('ob.liens_sortants'), 'fleche', tableLiens(o.sortants, 'sortant'), { flush: o.sortants.length > 0 }),
    carte(t('ob.liens_entrants'), 'fleche-g', tableLiens(o.entrants, 'entrant'), { flush: o.entrants.length > 0, cls: 'carte-suite' }), blocCables ? h('div', { class: 'carte-suite' }, blocCables) : null);

  // historique
  ajouter(ob.panneaux.historique, carte(t('ob.o_historique'), 'history', o.changements.length ? tableChangements(o.changements, { avecObjet: false }) : vide(t('ob.aucun_changement'), 'history'), { flush: o.changements.length > 0 }));

  // voisinage
  vis = visionneuse('voisinage', { objet: id, hauteur: 'sch-zone-fiche' });
  ajouter(ob.panneaux.voisinage, h('section', { class: 'card' }, h('div', { class: 'card-body' }, h('p', { class: 'aide aide-haut' }, t('ob.voisinage_aide')), vis.el)));

  const a = o.attributs;
  const ph = h('div', { class: 'ph ph-pile' }, h('a', { class: 'retour', href: ancre('objects', { type: o.type }) }, ic('chev-l'), t('ob.retour', { t: libObjet(o.type) })),
    h('div', { class: 'fiche-titre' }, h('span', { class: 'fiche-ico' }, ic(ICONE_OBJET[o.type] || 'autre')), h('h1', null, o.nom), pastillePresence(o)),
    h('div', { class: 'fiche-sous' }, h('b', null, libObjet(o.type)), ' · ', icPlateforme(o.plateforme), ' ', h('a', { href: ancre('objects', { cible: o.cible_id }) }, o.cible),
      a.modele ? [' · ', String(a.modele)] : null, a.serie ? [' · ', t('ob.r_serie', { s: a.serie })] : null, ' · ', t('ob.vu_le', { d: relatif(o.dernier_vu) })));
  return { node: h('div', { class: 'page' }, ph, ob.barre, ...Object.values(ob.panneaux)), titre: o.nom, monte: () => { if (actif === 'voisinage') vis.charger(); }, detruire: () => vis.detruire() };
}
function detailLien(l) {
  const a = l.attributs || {};
  const morceaux = [];
  if (Array.isArray(a.protocoles) && a.protocoles.length) morceaux.push(t('ob.vu_par_proto', { p: a.protocoles.join(', ').toUpperCase() }));
  if (l.type === 'cable' && Array.isArray(a.vu_par) && a.vu_par.length === 1) morceaux.push(t('ob.un_seul_cote'));
  if (a.etiquette) morceaux.push(t('ob.etiquette', { e: a.etiquette }));
  if (a.vlan !== undefined) morceaux.push(t('ob.r_vlan', { n: a.vlan }));
  for (const [k, v] of Object.entries(a)) if (!['protocoles', 'etiquette', 'vlan', 'vu_par', 'cable_id'].includes(k)) morceaux.push(`${libAttribut(k)} : ${texteValeur(v)}`);
  return morceaux.length ? morceaux.join(' · ') : h('span', { class: 'faible' }, '—');
}

/* ================================================================== 3. Recherche (#/search?q=) */
function extraitSurligne(txt) {
  // le serveur entoure chaque correspondance de [ ] : morceaux en nœuds texte, correspondances dans <mark>
  const el = h('span', { class: 'extrait' });
  const re = /\[([^\]]*)\]/g;
  let i = 0, m;
  const s0 = String(txt || '');
  while ((m = re.exec(s0))) {
    if (m.index > i) el.append(document.createTextNode(s0.slice(i, m.index)));
    el.append(h('mark', null, m[1]));
    i = m.index + m[0].length;
  }
  if (i < s0.length) el.append(document.createTextNode(s0.slice(i)));
  return el;
}
async function ecranRecherche(params, signal) {
  const q = (params.get('q') || '').trim();
  await types();
  const rech = champRecherche('rch-q', q, t('tb.recherche'), v => { location.hash = ancre('search', { q: v }); });
  const tb = $('#tb-q');
  if (tb && tb.value !== q) { tb.value = q; $('#tb-search').classList.toggle('rempli', !!q); }
  if (!q) {
    const page = h('div', { class: 'page' }, entete(t('rch.titre'), t('rch.sous_vide')));
    page.append(h('section', { class: 'card' }, h('div', { class: 'card-body' }, h('div', { class: 'filtres' }, rech.el)), h('div', { class: 'card-body' }, h('ul', { class: 'aide-recherche' },
      ['rch.a_nom', 'rch.a_ip', 'rch.a_mac', 'rch.a_serie'].map(k => h('li', null, ic('search'), t(k)))))));
    return { node: page, monte: () => rech.input.focus() };
  }
  const r = await api('/api/v1/search?' + new URLSearchParams({ q, limite: 200 }).toString(), { signal });
  const page = h('div', { class: 'page' }, entete(t('rch.titre'), t('rch.sous', { n: nf(r.elements.length), q })));
  const lignes = r.elements.map(o => ligneCliquable(ancre('object', { id: o.id }), [
    h('td', { class: 'td-nom' }, h('span', { class: 'nom-pastille' }, lienObjet(o.id, o.nom, o.type, o.present), o.present ? null : h('span', { class: 'pill pill-warn pill-sm' }, t('ob.disparu')))),
    h('td', { class: 'nowrap' }, libObjet(o.type)),
    h('td', { class: 'td-cible' }, icPlateforme(o.plateforme), ' ', o.cible),
    h('td', { class: 'td-extrait' }, extraitSurligne(o.extrait))], o.present ? '' : 'inactive'));
  const corps = lignes.length ? h('div', { class: 'tbl-wrap' }, h('table', { class: 'tbl tbl-recherche' }, h('caption', { class: 'sr-only' }, t('rch.titre')),
    h('thead', null, h('tr', null, [t('col.nom'), t('col.type'), t('col.cible'), t('rch.correspondance')].map(x => h('th', { scope: 'col' }, x)))), h('tbody', null, lignes)))
    : videGrand('search', t('rch.aucun_titre', { q }), t('rch.aucun_texte'));
  page.append(h('section', { class: 'card' }, h('div', { class: 'card-body' }, h('div', { class: 'filtres' }, rech.el, r.elements.length >= 200 ? h('span', { class: 'faible petit' }, t('rch.limite')) : null)),
    h('div', { class: 'card-body' + (lignes.length ? ' flush' : '') }, corps)));
  return { node: page, titre: t('rch.titre_q', { q }) };
}

/* ================================================================== 4. Schémas (#/diagrams?vue=) */
async function ecranSchemas(params) {
  const actif = VUES.includes(params.get('vue')) ? params.get('vue') : 'reseau';
  const vis = {};
  const ob = onglets('sch', VUES.map(v => [v, t('sch.v_' + v), ICONE_VUE[v]]), actif, v => {
    remplacerAncre(ancre('diagrams', { vue: v === 'reseau' ? '' : v }));
    if (!vis[v]) { vis[v] = visionneuse(v); ajouter(ob.panneaux[v], h('p', { class: 'aide aide-haut' }, t('sch.d_' + v)), vis[v].el); vis[v].charger(); }
  });
  vis[actif] = visionneuse(actif);
  ajouter(ob.panneaux[actif], h('p', { class: 'aide aide-haut' }, t('sch.d_' + actif)), vis[actif].el);
  const page = h('div', { class: 'page page-schemas' }, entete(t('nav.schemas'), t('sch.sous')), ob.barre, h('section', { class: 'card' }, h('div', { class: 'card-body' }, Object.values(ob.panneaux))));
  return { node: page, monte: () => vis[actif].charger(), detruire: () => Object.values(vis).forEach(v => v.detruire()) };
}

/* ================================================================== 5. Changements (#/changes), collectes (#/collections, #/collection?id=) */
async function ecranChangements(params, signal) {
  const brut = params.get('periode');
  const f = { nature: params.get('nature') || '', type: params.get('type') || '', cible: params.get('cible') || '', periode: brut === null ? '30' : brut === 'tout' ? '' : (PERIODES.includes(brut) ? brut : '30'), page: Math.max(0, Number(params.get('page') || 0) || 0) };
  const q = new URLSearchParams({ limite: PAGE, debut: f.page * PAGE });
  if (f.nature && NATURES.includes(f.nature)) q.set('nature', f.nature);
  if (f.type) q.set('type', f.type);
  if (f.cible) q.set('cible', f.cible);
  if (f.periode) q.set('depuis', String(Math.floor(maintenantS() - Number(f.periode) * 86400)));
  const [r, cibles, ty] = await Promise.all([api('/api/v1/changes?' + q.toString(), { signal }), api('/api/v1/targets', { signal }), types()]);
  const etatAncre = chg => { const n = Object.assign({}, f, { page: '' }, chg); n.periode = n.periode === '30' ? '' : (n.periode === '' ? 'tout' : n.periode); return n; };
  const aller = chg => { location.hash = ancre('changes', etatAncre(chg)); };
  const sNat = choix([['', t('chg.toutes_natures')], ...NATURES.map(n => [n, libNature(n)])], f.nature, { 'aria-label': t('col.nature') });
  sNat.addEventListener('change', () => aller({ nature: sNat.value }));
  const sType = choix([['', t('ob.tous_types')], ...Object.keys(ty.objets || {}).sort((a, b) => ORDRE_OBJETS.indexOf(a) - ORDRE_OBJETS.indexOf(b)).map(x => [x, libObjet(x)])], f.type, { 'aria-label': t('col.type') });
  sType.addEventListener('change', () => aller({ type: sType.value }));
  const sCible = choix([['', t('ob.toutes_cibles')], ...cibles.map(c => [c.id, c.nom])], f.cible, { 'aria-label': t('col.cible') });
  sCible.addEventListener('change', () => aller({ cible: sCible.value }));
  const seg = segments(PERIODES.map(p => [p, t('chg.p_' + (p || 'tout'))]), f.periode, v => ancre('changes', etatAncre({ periode: v })), t('chg.periode'));
  const filtres = f.nature || f.type || f.cible;
  const corps = r.elements.length ? tableChangements(r.elements) : videGrand('history', t('chg.aucun_titre'), filtres ? t('chg.aucun_filtre') : t('chg.aucun_texte'));
  const page = h('div', { class: 'page' }, entete(t('nav.changements'), t('chg.sous', { n: nf(r.total) })),
    h('section', { class: 'card' }, h('div', { class: 'card-body barre-filtres' }, h('div', { class: 'filtres' }, seg, sNat, sType, sCible,
      filtres ? h('a', { class: 'btn btn-sm btn-ghost', href: '#/changes' }, ic('x'), t('commun.effacer_filtres')) : null)),
    h('div', { class: 'card-body' + (r.elements.length ? ' flush' : '') }, corps),
    r.total > PAGE ? h('div', { class: 'card-body' }, pagination(r.total, f.page, aller)) : null));
  return { node: page };
}
function resumeTotaux(tx) {
  if (!tx || tx.objets === undefined) return '—';
  const p = [t('colt.r_objets', { n: nf(tx.objets || 0) })];
  const evol = [];
  if (tx.ajouts) evol.push(t('colt.r_ajouts', { n: nf(tx.ajouts) }));
  if (tx.modifications) evol.push(t('colt.r_modifs', { n: nf(tx.modifications) }));
  if (tx.disparitions) evol.push(t('colt.r_disparitions', { n: nf(tx.disparitions) }));
  if (tx.liens_ajoutes || tx.liens_retires) evol.push(t('colt.r_liens', { a: nf(tx.liens_ajoutes || 0), r: nf(tx.liens_retires || 0) }));
  return p.concat(evol.length ? evol : [t('colt.r_inchange')]).join(' · ');
}
async function ecranCollectes(params, signal) {
  const cible = params.get('cible') || '';
  const [liste, cibles] = await Promise.all([api('/api/v1/collections?' + new URLSearchParams(Object.assign({ limite: 300 }, cible ? { cible } : {})).toString(), { signal }), api('/api/v1/targets', { signal })]);
  const sCible = choix([['', t('ob.toutes_cibles')], ...cibles.map(c => [c.id, c.nom])], cible, { 'aria-label': t('col.cible') });
  sCible.addEventListener('change', () => { location.hash = ancre('collections', { cible: sCible.value }); });
  const lignes = liste.map(x => ligneCliquable(ancre('collection', { id: x.id }), [
    h('td', { class: 'nowrap' }, h('a', { href: ancre('collection', { id: x.id }) }, fmtDateHeure(x.debut)), h('div', { class: 'faible petit' }, relatif(x.debut))),
    h('td', { class: 'td-nom' }, x.cible || h('span', { class: 'faible' }, t('colt.cible_supprimee'))),
    h('td', null, libDeclencheur(x.declencheur), x.auteur ? h('div', { class: 'faible petit' }, x.auteur) : null),
    h('td', null, pastilleCollecte(x)),
    h('td', { class: 'nowrap num' }, libDuree(x.debut, x.fin)),
    h('td', { class: 'td-res' }, x.etat === 'erreur' ? h('span', { class: 'danger-txt', title: x.erreur || '' }, libErreur(x.erreur_cle)) : resumeTotaux(x.totaux),
      (x.avertissements || []).length ? h('div', { class: 'warn-txt petit' }, ic('alert'), ' ', t('colt.avertissements', { n: nf(x.avertissements.length) })) : null)]));
  const corps = lignes.length ? h('div', { class: 'tbl-wrap' }, h('table', { class: 'tbl tbl-collectes' }, h('caption', { class: 'sr-only' }, t('nav.collectes')),
    h('thead', null, h('tr', null, [t('col.debut'), t('col.cible'), t('col.declencheur'), t('col.etat')].map(x => h('th', { scope: 'col' }, x)), h('th', { scope: 'col', class: 'num' }, t('col.duree')), h('th', { scope: 'col' }, t('col.resultat')))),
    h('tbody', null, lignes))) : videGrand('collecte', t('colt.aucune_titre'), t('colt.aucune_texte'));
  return { node: h('div', { class: 'page' }, entete(t('nav.collectes'), t('colt.sous', { n: nf(liste.length) })),
    h('section', { class: 'card' }, h('div', { class: 'card-body barre-filtres' }, h('div', { class: 'filtres' }, sCible)), h('div', { class: 'card-body' + (lignes.length ? ' flush' : '') }, corps))) };
}
async function ecranCollecte(params, signal) {
  const id = Number(params.get('id'));
  if (!Number.isInteger(id) || id < 1) throw new Error(t('colt.introuvable'));
  const [x] = await Promise.all([api('/api/v1/collections/' + id, { signal }), types()]);
  const tx = x.totaux || {};
  const tuile = (lib, n, cls = '') => h('div', { class: 'kpi ' + cls }, h('div', { class: 'top' }, lib), h('div', { class: 'big' }, nf(n || 0)));
  const ph = h('div', { class: 'ph ph-pile' }, h('a', { class: 'retour', href: ancre('collections', { cible: x.cible_id }) }, ic('chev-l'), t('colt.retour')),
    h('div', { class: 'fiche-titre' }, h('h1', null, t('colt.titre_de', { c: x.cible || '—' })), pastilleCollecte(x)),
    h('div', { class: 'fiche-sous' }, fmtDateHeure(x.debut), ' · ', libDeclencheur(x.declencheur), x.auteur ? [' · ', x.auteur] : null, ' · ', t('colt.duree', { d: libDuree(x.debut, x.fin) })));
  const blocs = [];
  if (x.etat === 'erreur') blocs.push(h('div', { class: 'note note-danger note-bandeau' }, ic('alert'), h('span', null, h('b', null, libErreur(x.erreur_cle)), x.erreur ? h('div', { class: 'petit mono coupe' }, x.erreur) : null)));
  if (x.etat === 'ok') blocs.push(h('div', { class: 'kpi-row kpi-collecte' }, tuile(t('colt.k_objets'), tx.objets), tuile(t('colt.k_ajouts'), tx.ajouts, 'kpi-ajout'), tuile(t('colt.k_modifs'), tx.modifications, 'kpi-modif'),
    tuile(t('colt.k_disparitions'), tx.disparitions, 'kpi-disp'), tuile(t('colt.k_liens'), (tx.liens_ajoutes || 0) + (tx.liens_retires || 0))));
  if ((x.avertissements || []).length) blocs.push(carte(t('colt.avert_titre'), 'alert', h('ul', { class: 'liste-simple' }, x.avertissements.map(a => h('li', null, a)))));
  blocs.push(carte(t('colt.changements'), 'history', x.changements.length ? tableChangements(x.changements, { avecCible: false }) : vide(t(x.etat === 'ok' ? 'colt.aucun_chg' : 'colt.aucun_chg_erreur'), 'check'), { flush: x.changements.length > 0, cls: 'carte-suite' }));
  return { node: h('div', { class: 'page' }, ph, ...blocs), titre: t('colt.titre_de', { c: x.cible || '—' }) };
}

/* ================================================================== 6. Câblage (#/cables?onglet=) */
async function ecranCables(params, signal) {
  const actif = params.get('onglet') === 'declares' ? 'declares' : 'decouverts';
  // câbles découverts : /api/v1/links (liens « cable » présents, avec l'équipement de chaque extrémité) ;
  // câbles déclarés : /api/v1/cables
  const [liens, declares] = await Promise.all([api('/api/v1/links?type=cable&limite=5000', { signal }), api('/api/v1/cables', { signal }), types()]);
  const deduits = liens.elements.filter(l => l.origine !== 'manuel');
  const extremite = (l, c) => [lienObjet(l[c + '_id'], l[c + '_nom'], l[c + '_type'], l[c + '_present']),
    h('div', { class: 'faible petit' }, l[c + '_equipement_id'] ? h('a', { href: ancre('object', { id: l[c + '_equipement_id'] }) }, l[c + '_equipement']) : '—')];
  const tblDed = deduits.length ? h('div', { class: 'tbl-wrap' }, h('table', { class: 'tbl tbl-cables' }, h('caption', { class: 'sr-only' }, t('cab.decouverts')),
    h('thead', null, h('tr', null, h('th', { scope: 'col' }, t('cab.extremite_a')), h('th', { scope: 'col', class: 'td-fl' }, h('span', { class: 'sr-only' }, t('cab.relie'))), h('th', { scope: 'col' }, t('cab.extremite_b')), h('th', { scope: 'col' }, t('cab.preuve')))),
    h('tbody', null, deduits.map(l => {
      const a = l.attributs || {};
      return h('tr', null, h('td', { class: 'td-nom' }, extremite(l, 'a')), h('td', { class: 'td-fl', 'aria-hidden': 'true' }, ic('cable')), h('td', { class: 'td-nom' }, extremite(l, 'b')),
        h('td', null, h('span', { class: 'nom-pastille' }, pastilleOrigine(l.origine), Array.isArray(a.protocoles) && a.protocoles.length ? h('span', { class: 'puce mono' }, a.protocoles.join(' / ').toUpperCase()) : null)));
    })))) : videGrand('cable', t('cab.aucun_decouvert_titre'), t('cab.aucun_decouvert_texte'));
  const tblDecl = declares.length ? h('div', { class: 'tbl-wrap' }, h('table', { class: 'tbl tbl-cables' }, h('caption', { class: 'sr-only' }, t('cab.declares')),
    h('thead', null, h('tr', null, h('th', { scope: 'col' }, t('cab.extremite_a')), h('th', { scope: 'col', class: 'td-fl' }, h('span', { class: 'sr-only' }, t('cab.relie'))), h('th', { scope: 'col' }, t('cab.extremite_b')),
      h('th', { scope: 'col' }, t('cab.etiquette')), h('th', { scope: 'col' }, t('cab.declare')), h('th', { scope: 'col' }, h('span', { class: 'sr-only' }, t('col.actions'))))),
    h('tbody', null, declares.map(c => h('tr', null,
      h('td', { class: 'td-nom' }, lienObjet(c.a_id, c.a_nom, null), c.a_equipement ? h('div', { class: 'faible petit' }, c.a_equipement) : null),
      h('td', { class: 'td-fl', 'aria-hidden': 'true' }, ic('cable')),
      h('td', { class: 'td-nom' }, lienObjet(c.b_id, c.b_nom, null), c.b_equipement ? h('div', { class: 'faible petit' }, c.b_equipement) : null),
      h('td', null, c.etiquette ? h('span', { class: 'puce mono' }, c.etiquette) : h('span', { class: 'faible' }, '—'), c.note ? h('div', { class: 'faible petit note-cable' }, c.note) : null),
      h('td', { class: 'nowrap' }, c.auteur || '—', h('div', { class: 'faible petit' }, fmtDate(c.cree))),
      h('td', { class: 'td-actions' }, estOperateur() ? h('button', { type: 'button', class: 'btn btn-sm btn-ghost btn-danger', title: t('cab.retirer'), 'aria-label': t('cab.retirer_de', { a: c.a_nom, b: c.b_nom }), onclick: () => retirerCable(c) }, ic('trash')) : null)))))) :
    videGrand('cable', t('cab.aucun_declare_titre'), t('cab.aucun_declare_texte'), estOperateur() ? bouton(t('cab.declarer'), { ico: 'plus', cls: 'btn-primary', onclick: () => dialogueCable() }) : null);
  const ob = onglets('cab', [['decouverts', t('cab.decouverts'), 'carte', deduits.length], ['declares', t('cab.declares'), 'edit', declares.length]], actif, x => remplacerAncre(ancre('cables', { onglet: x === 'decouverts' ? '' : x })));
  ajouter(ob.panneaux.decouverts, h('section', { class: 'card' }, h('div', { class: 'card-body' }, h('p', { class: 'aide aide-haut' }, t('cab.decouverts_aide'))), h('div', { class: 'card-body' + (deduits.length ? ' flush' : '') }, tblDed)));
  ajouter(ob.panneaux.declares, h('section', { class: 'card' }, h('div', { class: 'card-body' }, h('p', { class: 'aide aide-haut' }, t('cab.declares_aide'))), h('div', { class: 'card-body' + (declares.length ? ' flush' : '') }, tblDecl)));
  const actions = [h('a', { class: 'btn', href: ancre('diagrams', { vue: 'physique' }) }, ic('schema'), t('cab.voir_schema'))];
  if (estOperateur()) actions.push(bouton(t('cab.declarer'), { ico: 'plus', cls: 'btn-primary', onclick: () => dialogueCable() }));
  return { node: h('div', { class: 'page' }, entete(t('nav.cablage'), t('cab.sous', { d: nf(deduits.length), m: nf(declares.length) }), actions), ob.barre, ...Object.values(ob.panneaux)) };
}
async function retirerCable(c) {
  if (!await confirmer(t('cab.retirer_titre'), t('cab.retirer_texte', { a: c.a_nom, b: c.b_nom }), t('cab.retirer'))) return;
  try { await api('/api/v1/cables/' + c.id, { method: 'DELETE' }); toast(t('cab.retire', { a: c.a_nom, b: c.b_nom })); rafraichirCompteurs(); router(); }
  catch (e) { toast(e.message, true); }
}
/* choix d'un port (interface d'équipement ou port de switch) par recherche : nom, alias, adresse MAC ou IP */
function choixPort(lib, initial) {
  const etat = { port: initial || null, minuterie: null, seq: 0 };
  const idl = 'lp-' + Math.random().toString(36).slice(2, 8);
  const saisie = entree({ type: 'search', role: 'combobox', 'aria-expanded': 'false', 'aria-controls': idl, 'aria-autocomplete': 'list', maxLength: 100 });
  const listeEl = h('ul', { class: 'liste-ports', role: 'listbox', id: idl, hidden: true, 'aria-label': lib });
  const choisi = h('div', { class: 'port-choisi', hidden: true });
  saisie.id = idl + '-q';
  saisie.setAttribute('aria-describedby', idl + '-aide');
  const zoneSaisie = h('div', { class: 'port-saisie' }, saisie, listeEl);
  const el = h('div', { class: 'choix-port' }, h('div', { class: 'champ' }, h('label', { for: saisie.id }, lib), zoneSaisie, h('div', { class: 'aide', id: idl + '-aide' }, t('cab.recherche_aide'))), choisi);
  function montrer() {
    const p = etat.port;
    choisi.hidden = !p; zoneSaisie.hidden = !!p;
    el.classList.toggle('a-choisi', !!p);
    if (p) put(choisi, icObjet(p.type), h('span', { class: 'pc-txt' }, h('b', null, p.nom), h('span', { class: 'faible petit' }, [libObjet(p.type), p.cible, p.ref && p.ref !== p.nom ? p.ref : null].filter(Boolean).join(' · '))),
      h('button', { type: 'button', class: 'btn btn-sm btn-ghost', onclick: () => { etat.port = null; montrer(); saisie.focus(); } }, t('cab.changer')));
  }
  async function chercher() {
    const q = saisie.value.trim();
    const n = ++etat.seq;
    if (q.length < 2) { listeEl.hidden = true; saisie.setAttribute('aria-expanded', 'false'); return; }
    let res = [];
    try {
      const reqs = CABLABLES.map(ty => api('/api/v1/objects?' + new URLSearchParams({ type: ty, q, limite: 30 }).toString()).then(r => r.elements));
      reqs.push(api('/api/v1/search?' + new URLSearchParams({ q, limite: 60 }).toString()).then(r => r.elements.filter(o => CABLABLES.includes(o.type))));
      const vus = new Set();
      for (const l of await Promise.all(reqs)) for (const o of l) if (!vus.has(o.id) && o.present) { vus.add(o.id); res.push(o); }
    } catch (e) { res = []; }
    if (n !== etat.seq) return;
    put(listeEl, res.length ? res.slice(0, 40).map((o, i) => h('li', { role: 'option', id: `${idl}-${i}`, tabIndex: -1, class: 'lp-opt', dataset: { i: String(i) } },
      icObjet(o.type), h('span', { class: 'pc-txt' }, h('b', null, o.nom), h('span', { class: 'faible petit' }, [libObjet(o.type), o.equipement || o.cible, (o.attributs || {}).alias].filter(Boolean).join(' · ')))))
      : h('li', { class: 'lp-vide' }, t('cab.aucun_port')));
    listeEl._res = res;
    listeEl.hidden = false; saisie.setAttribute('aria-expanded', 'true');
  }
  function prendre(i) {
    const o = (listeEl._res || [])[i];
    if (!o) return;
    etat.port = { id: o.id, nom: o.nom, type: o.type, cible: o.cible, ref: o.ref };
    listeEl.hidden = true; saisie.setAttribute('aria-expanded', 'false'); saisie.value = '';
    montrer();
  }
  saisie.addEventListener('input', () => { clearTimeout(etat.minuterie); etat.minuterie = setTimeout(chercher, 250); });
  saisie.addEventListener('keydown', ev => {
    if (ev.key === 'ArrowDown' && !listeEl.hidden) { ev.preventDefault(); const p = $('.lp-opt', listeEl); if (p) p.focus(); }
    else if (ev.key === 'Enter') { ev.preventDefault(); if (!listeEl.hidden && (listeEl._res || []).length === 1) prendre(0); }
  });
  listeEl.addEventListener('click', ev => { const li = ev.target.closest('.lp-opt'); if (li) prendre(Number(li.dataset.i)); });
  listeEl.addEventListener('keydown', ev => {
    const li = ev.target.closest('.lp-opt');
    if (!li) return;
    if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); prendre(Number(li.dataset.i)); }
    else if (ev.key === 'ArrowDown') { ev.preventDefault(); (li.nextElementSibling || li).focus(); }
    else if (ev.key === 'ArrowUp') { ev.preventDefault(); if (li.previousElementSibling) li.previousElementSibling.focus(); else saisie.focus(); }
    else if (ev.key === 'Escape') { ev.preventDefault(); ev.stopPropagation(); listeEl.hidden = true; saisie.focus(); }
  });
  montrer();
  return { el, valeur: () => etat.port, focus: () => (etat.port ? null : saisie.focus()) };
}
function dialogueCable(depuis = null) {
  const dl = fenetre(t('cab.declarer_titre'), { large: true });
  const err = erreurForm();
  const a = choixPort(t('cab.port_a'), depuis), b = choixPort(t('cab.port_b'), null);
  const iEtiq = entree({ maxLength: 80 });
  const iNote = h('textarea', { class: 'input', rows: 2, maxLength: 500 });
  const bt = h('button', { class: 'btn btn-primary', type: 'submit' }, ic('check'), t('cab.enregistrer'));
  const form = h('form', { class: 'form-pile', novalidate: true },
    h('p', { class: 'wiz-lead' }, t('cab.declarer_lead')),
    h('div', { class: 'form-2 ports-ab' }, a.el, b.el),
    h('div', { class: 'form-2' }, champ(t('cab.etiquette'), iEtiq, t('cab.etiquette_aide')), champ(t('cab.note'), iNote, t('cab.note_aide'))),
    h('div', { class: 'note' }, ic('lock'), h('span', null, t('cab.lecture_seule'))),
    err, h('div', { class: 'btn-ligne' }, bouton(t('commun.annuler'), { cls: 'btn-ghost', onclick: () => dl.fermer() }), bt));
  form.addEventListener('submit', ev => {
    ev.preventDefault();
    const pa = a.valeur(), pb = b.valeur();
    if (!pa || !pb) { err.textContent = t('cab.err_ports'); return; }
    if (pa.id === pb.id) { err.textContent = t('cab.err_meme'); return; }
    envoyer(bt, err, async () => {
      const r = await api('/api/v1/cables', { method: 'POST', body: { a_id: pa.id, b_id: pb.id, etiquette: iEtiq.value.trim(), note: iNote.value.trim() } });
      dl.fermer(); toast(t('cab.cree', { a: r.a_nom, b: r.b_nom })); rafraichirCompteurs(); router();
    });
  });
  put(dl.el, form);
  setTimeout(() => (depuis ? b.focus() : a.focus()), 40);
}

/* ================================================================== 7. Cibles (#/targets) */
async function ecranCibles(params, signal) {
  const [cibles, ty] = await Promise.all([api('/api/v1/targets', { signal }), types()]);
  const actions = [h('a', { class: 'btn btn-ghost', href: '#/collections' }, ic('collecte'), t('nav.collectes'))];
  if (estOperateur() && cibles.some(c => c.type !== 'import' && c.actif)) actions.push(bouton(t('cible.collecter_tout'), { ico: 'play', onclick: ev => collecterTout(ev.currentTarget) }));
  if (estAdmin()) actions.push(bouton(t('cible.ajouter'), { ico: 'plus', cls: 'btn-primary', onclick: () => assistantCible(ty) }));
  const lignes = cibles.map(c => h('tr', { class: c.actif ? null : 'inactive' },
    h('td', null, pastilleCible(c), c.actif ? null : h('div', { class: 'faible petit' }, t('commun.inactif'))),
    h('td', { class: 'td-nom' }, icPlateforme(c.plateforme), ' ', h('b', null, c.nom), h('div', { class: 'faible petit' }, libPlateType(c)),
      c.type === 'import' ? null : h('div', { class: 'petit nowrap mono' }, c.hote + (c.port ? ':' + c.port : ''))),
    h('td', null, pastilleIdentite(c), c.type !== 'import' ? h('div', { class: 'faible petit' }, c.identifiants ? t('cible.ident_oui') : h('span', { class: 'warn-txt' }, t('cible.ident_non'))) : null),
    h('td', { class: 'num' }, c.nb_objets ? h('a', { href: ancre('objects', { cible: c.id }) }, nf(c.nb_objets)) : '0'),
    h('td', null, h('span', { class: 'nowrap' }, c.derniere_collecte ? relatif(c.derniere_collecte) : '—'),
      c.etat === 'erreur' ? h('div', { class: 'danger-txt petit erreur-cible', title: c.erreur || '' }, libErreur(c.erreur_cle)) : null),
    h('td', { class: 'td-actions' }, actionsCible(c, ty))));
  const table = h('div', { class: 'tbl-wrap' }, h('table', { class: 'tbl tbl-cibles' }, h('caption', { class: 'sr-only' }, t('nav.cibles')),
    h('thead', null, h('tr', null, [t('col.etat'), t('col.cible_adresse'), t('col.identite')].map(x => h('th', { scope: 'col' }, x)), h('th', { scope: 'col', class: 'num' }, t('col.objets')), h('th', { scope: 'col' }, t('col.derniere_collecte')), h('th', { scope: 'col' }, h('span', { class: 'sr-only' }, t('col.actions'))))),
    h('tbody', null, lignes)));
  const corps = cibles.length ? table : videGrand('target', t('cible.vide_titre'), t('cible.vide_texte'),
    estAdmin() ? bouton(t('cible.ajouter'), { ico: 'plus', cls: 'btn-primary', onclick: () => assistantCible(ty) }) : null);
  const ko = cibles.filter(c => c.etat === 'erreur').length;
  const page = h('div', { class: 'page' }, entete(t('nav.cibles'), t('cible.sous', { n: nf(cibles.length), k: nf(ko) }), actions),
    h('div', { class: 'note note-bandeau' }, ic('eye'), h('span', null, h('b', null, t('cible.lecture_seule')), ' ', t('cible.lecture_seule_detail'))),
    h('section', { class: 'card' }, h('div', { class: 'card-body flush' }, corps)));
  return { node: page, monte: () => { if (params.get('ajout') === '1' && estAdmin()) { remplacerAncre('#/targets'); assistantCible(ty); } } };
}
function pastilleIdentite(c) {
  if (c.type === 'import') return h('span', { class: 'pill' }, ic('file'), t('cible.id_fichier'));
  if (c.cle_hote) return h('span', { class: 'pill pill-ok', title: c.cle_hote }, ic('key'), t('cible.id_ssh'));
  if (c.moteur_snmp) return h('span', { class: 'pill pill-ok', title: groupes2(c.moteur_snmp) }, ic('key'), t('cible.id_snmp'));
  if ((c.options || {}).snmp_version === '2c') return h('span', { class: 'pill pill-warn' }, ic('alert'), t('cible.id_v2c'));
  if (c.verification === 'autorite') return h('span', { class: 'pill pill-ok' }, ic('lock'), t('cible.id_autorite'));
  if (c.empreinte) return h('span', { class: 'pill pill-ok', title: groupes2(c.empreinte) }, ic('lock'), t('cible.id_epingle'));
  return h('span', { class: 'pill pill-warn' }, ic('alert'), t('cible.id_aucune'));
}
function actionsCible(c, ty) {
  const z = h('div', { class: 'actions-ligne' });
  if (estOperateur() && c.type !== 'import') z.appendChild(h('button', { type: 'button', class: 'btn btn-sm', title: t('cible.collecter'), 'aria-label': t('cible.collecter_de', { c: c.nom }), onclick: ev => collecterCible(ev.currentTarget, c) }, ic('play')));
  if (estOperateur() && c.type === 'import') z.appendChild(h('button', { type: 'button', class: 'btn btn-sm', title: t('cible.importer'), 'aria-label': t('cible.importer_de', { c: c.nom }), onclick: () => dialogueImport(c, ty) }, ic('upload')));
  z.appendChild(h('a', { class: 'btn btn-sm btn-ghost', href: ancre('collections', { cible: c.id }), title: t('cible.historique'), 'aria-label': t('cible.historique_de', { c: c.nom }) }, ic('collecte')));
  if (estAdmin()) {
    z.appendChild(h('button', { type: 'button', class: 'btn btn-sm btn-ghost', title: t('commun.modifier'), 'aria-label': t('cible.modifier_de', { c: c.nom }), onclick: () => dialogueModifierCible(c, ty) }, ic('edit')));
    z.appendChild(h('button', { type: 'button', class: 'btn btn-sm btn-ghost btn-danger', title: t('commun.supprimer'), 'aria-label': t('cible.supprimer_de', { c: c.nom }), onclick: () => supprimerCible(c) }, ic('trash')));
  }
  return z;
}
function toastCollecte(nom, r) {
  if (r.etat === 'ok') toast(t('cible.collecte_ok', { c: nom, n: nf((r.totaux || {}).objets || 0), r: resumeTotaux(r.totaux) }));
  else toast(t('cible.collecte_ko', { c: nom, e: libErreur(r.erreur_cle) }), true);
}
async function collecterCible(btn, c) {
  btn.disabled = true;
  btn.classList.add('occupe');
  toast(t('cible.collecte_en_cours', { c: c.nom }));
  try { toastCollecte(c.nom, await api(`/api/v1/run/${c.id}`, { method: 'POST', body: {} })); rafraichirCompteurs(); router(); }
  catch (e) { toast(e.message, true); } finally { btn.disabled = false; btn.classList.remove('occupe'); }
}
async function supprimerCible(c) {
  if (!await confirmer(t('cible.suppr_titre', { c: c.nom }), t('cible.suppr_texte', { c: c.nom, n: nf(c.nb_objets) }), t('commun.supprimer'))) return;
  try { await api('/api/v1/targets/' + c.id, { method: 'DELETE' }); toast(t('cible.supprimee', { c: c.nom })); rafraichirCompteurs(); router(); }
  catch (e) { toast(e.message, true); }
}
/* import d'un fichier de collecte : 1. télécharger le script, 2. l'exécuter sur le système, 3. envoyer le fichier */
function dialogueImport(c, ty) {
  const dl = fenetre(t('imp.titre', { c: c.nom }), { large: true });
  const err = erreurForm();
  const fichier = h('input', { type: 'file', class: 'input input-fichier', accept: '.json,application/json' });
  // empreinte SHA-256 de chaque script, à comparer avant de le lancer
  const propres = (ty.collecteurs || []).filter(s_ => (c.plateforme === 'hyperv' ? /\.ps1$/ : ['linux', 'kvm'].includes(c.plateforme) ? /\.sh$/ : /./).test(s_.nom));
  const scripts = propres.length ? [h('ul', { class: 'scripts' }, propres.map(s_ => h('li', null, ic('terminal'),
    h('span', { class: 'sc-txt' }, h('span', { class: 'mono' }, s_.nom), h('span', { class: 'faible petit' }, t(/\.ps1$/.test(s_.nom) ? 'imp.script_ps1' : 'imp.script_sh')),
      s_.sha256 ? h('code', { class: 'mono sc-sha', title: 'SHA-256' }, 'SHA-256 ', s_.sha256) : null),
    h('span', { class: 'faible petit nowrap' }, octets(s_.taille)),
    bouton(t('commun.telecharger'), { ico: 'download', cls: 'btn-sm', onclick: ev => telecharger(ev.currentTarget, '/api/v1/collectors/' + encodeURIComponent(s_.nom), s_.nom) })))),
    h('p', { class: 'aide' }, t('imp.comparer_sha'))] : vide(t('imp.aucun_script'), 'info');
  const bt = h('button', { class: 'btn btn-primary', type: 'submit' }, ic('upload'), t('imp.envoyer'));
  const zone = h('div', { 'aria-live': 'polite' });
  const form = h('form', { class: 'form-pile', novalidate: true },
    h('ol', { class: 'etapes-import' },
      h('li', null, h('b', null, t('imp.e1')), h('p', { class: 'aide' }, t('imp.e1_aide')), scripts),
      h('li', null, h('b', null, t('imp.e2')), h('p', { class: 'aide' }, t('imp.e2_aide'))),
      h('li', null, h('b', null, t('imp.e3')), champ(t('imp.fichier'), fichier, t('imp.fichier_aide', { p: libPlateforme(c.plateforme) })))),
    c.plateforme === 'autre' ? h('div', { class: 'note note-ka' }, ic('dossier'), h('span', null, t('imp.kartovia'))) : null,
    h('div', { class: 'note' }, ic('lock'), h('span', null, t('imp.note'))),
    err, zone, h('div', { class: 'btn-ligne' }, bouton(t('commun.fermer'), { cls: 'btn-ghost', onclick: () => { dl.fermer(); router(); } }), bt));
  form.addEventListener('submit', ev => {
    ev.preventDefault();
    const f = fichier.files[0];
    if (!f) { err.textContent = t('imp.err_fichier'); return; }
    if (f.size > 32 * 1024 * 1024) { err.textContent = t('imp.err_taille'); return; }
    envoyer(bt, err, async () => {
      const nomF = f.name.replace(/[^\x20-\x7e]/g, '_').slice(0, 120);
      const r = await api(`/api/v1/imports/${c.id}`, { method: 'POST', corpsBrut: await f.arrayBuffer(), headers: { 'X-Nom-Fichier': nomF } });
      const ok = r.etat === 'ok';
      put(zone, h('div', { class: 'resultat ' + (ok ? 'ok' : 'attention') }, ic(ok ? 'check' : 'alert'),
        h('span', null, h('b', null, ok ? t('imp.ok', { n: nf((r.totaux || {}).objets || 0) }) : libErreur(r.erreur_cle)), ' ', ok ? resumeTotaux(r.totaux) : '',
          ok ? h('div', null, h('a', { href: ancre('collection', { id: r.id }), onclick: () => dl.fermer() }, t('imp.voir_collecte'))) : null)));
      fichier.value = '';
      rafraichirCompteurs();
    });
  });
  put(dl.el, form);
}
/* relevé puis approbation de l'identité présentée (certificat TLS, clé d'hôte SSH, moteur SNMPv3) : aucun identifiant envoyé */
function blocApprobation(lire) {
  const zone = h('div', { class: 'approbation' });
  const etat = { identite: null };
  const caseOk = caseACocher('', false);
  const bt = bouton(t('cible.relever'), { ico: 'search', cls: 'btn-primary' });
  const res = h('div', { class: 'releve-res', 'aria-live': 'polite' });
  bt.addEventListener('click', async () => {
    etat.identite = null; caseOk.input.checked = false;
    put(res, chargement());
    bt.disabled = true;
    try {
      const f = await lire();
      etat.identite = f;
      const tr = f.transport;
      put(caseOk.el.lastChild, t('cible.approuver_' + tr));
      // coupure de ligne seulement entre deux octets
      const coupe = v => groupes2(v).split(':').flatMap((g, i) => (i ? [':', h('wbr'), g] : [g]));
      const valeur = tr === 'ssh' ? f.empreinte : tr === 'snmp' ? coupe(f.moteur) : coupe(f.empreinte);
      const brute = tr === 'ssh' ? f.empreinte : groupes2(tr === 'snmp' ? f.moteur : f.empreinte);
      const lignes = tr === 'ssh' ? [[t('cible.cle_type'), f.type || '—'], [t('cible.cle_bits'), f.bits ? nf(f.bits) : '—']]
        : tr === 'snmp' ? [[t('cible.snmp_version'), 'SNMPv3']]
          : [[t('cible.sujet'), f.sujet || '—'], [t('cible.noms'), (f.noms || []).join(', ') || '—'], [t('cible.emetteur'), (f.emetteur || '—') + (f.auto_signe ? ' — ' + t('cible.auto_signe') : '')],
            [t('cible.validite'), t('cible.du_au', { d1: fmtDate(f.debut), d2: fmtDate(f.fin) })], [t('cible.version_tls'), f.version_tls || '—']];
      put(res, h('div', { class: 'releve-carte' },
        h('div', { class: 'releve-emp' }, h('span', { class: 'lbl' }, t('cible.empreinte_' + tr)), h('code', { class: 'empreinte-grande' }, valeur),
          h('button', { type: 'button', class: 'btn btn-sm btn-ghost', onclick: () => copier(brute) }, ic('copy'), t('commun.copier'))),
        h('dl', { class: 'champs' }, lignes.map(([k, v]) => [h('dt', null, k), h('dd', null, v)])),
        h('div', { class: 'note note-warn' }, ic('alert'), h('span', null, h('b', null, t('cible.approuver_avert')), ' ', t('cible.approuver_avert_' + tr))),
        caseOk.el));
    } catch (e) { put(res, h('div', { class: 'resultat ko', role: 'alert' }, ic('alert'), h('span', null, e.message))); }
    finally { bt.disabled = false; }
  });
  ajouter(zone, h('div', { class: 'btn-ligne btn-ligne-g' }, bt, h('span', { class: 'aide' }, t('cible.relever_aide'))), res);
  return {
    el: zone,
    approuvee: () => (etat.identite && caseOk.input.checked ? etat.identite : null),
    relevee: () => !!etat.identite,
    reinitialiser: () => { etat.identite = null; put(res); },
  };
}
/* options propres au type : version SNMP, MD5 / v2c acceptés, famille du switch, authentification Redfish, plafond de VM */
function champsOptions(typ, opts = {}) {
  const z = { el: h('div', { class: 'form-pile' }), lire: () => ({}), version: () => '3' };
  if (typ.transport === 'snmp') {
    const sV = choix([['3', t('cible.snmp_v3')], ['2c', t('cible.snmp_v2c')]], String(opts.snmp_version || '3'));
    const cMd5 = caseACocher(t('cible.md5_accepte'), !!opts.md5_accepte);
    const cV2 = caseACocher(t('cible.v2c_accepte'), !!opts.v2c_accepte);
    const zV2 = h('div', { class: 'note note-danger' }, ic('alert'), h('span', null, h('b', null, t('cible.v2c_avert')), ' ', t('cible.v2c_avert_detail'), h('div', { class: 'case-v2c' }, cV2.el)));
    const zMd5 = h('div', { class: 'champ' }, cMd5.el, h('div', { class: 'aide' }, t('cible.md5_aide')));
    const maj = () => { zV2.hidden = sV.value !== '2c'; zMd5.hidden = sV.value === '2c'; };
    sV.addEventListener('change', maj); maj();
    ajouter(z.el, champ(t('cible.snmp_version'), sV, t('cible.snmp_version_aide')), zMd5, zV2);
    z.lire = () => (sV.value === '2c' ? { snmp_version: '2c', v2c_accepte: cV2.input.checked } : { snmp_version: '3', md5_accepte: cMd5.input.checked });
    z.version = () => sV.value;
    z.v2cAccepte = () => cV2.input.checked;
    z.selectVersion = sV;
    return z;
  }
  if (typ.id === 'ssh_switch') {
    const sF = choix([['', t('cible.famille_auto')], ['cisco_ios', t('cible.famille_ios')], ['dell_os10', t('cible.famille_os10')]], opts.famille || '');
    ajouter(z.el, champ(t('cible.famille'), sF, t('cible.famille_aide')));
    z.lire = () => (sF.value ? { famille: sF.value } : {});
    return z;
  }
  if (typ.id === 'redfish') {
    const sA = choix([['session', t('cible.auth_session')], ['basic', t('cible.auth_basic')]], opts.auth || 'session');
    ajouter(z.el, champ(t('cible.auth_redfish'), sA, t('cible.auth_redfish_aide')));
    z.lire = () => ({ auth: sA.value });
    return z;
  }
  if (typ.id === 'vsphere' || typ.id === 'proxmox') {
    const iM = entree({ type: 'number', min: 0, max: 20000, value: opts.vm_max !== undefined && opts.vm_max !== null ? opts.vm_max : '', class: 'input input-court' });
    ajouter(z.el, champ(t('cible.vm_max'), iM, t('cible.vm_max_aide')));
    z.lire = () => (iM.value === '' ? {} : { vm_max: Number(iM.value) });
    z.valider = () => (iM.value === '' || (Number.isInteger(Number(iM.value)) && Number(iM.value) >= 0 && Number(iM.value) <= 20000) ? null : t('cible.err_vm_max'));
    return z;
  }
  return z;
}
/* identifiants selon le type : jeton (Proxmox) ou utilisateur + mot de passe ; clé SSH ; SNMPv3 (USM) ou communauté v2c */
function champsIdentifiants(typ, existe, versionSnmp = '3') {
  const z = { el: h('div', { class: 'form-pile' }), lire: () => null, complet: () => true };
  const garde = existe ? t('cible.ident_garde') : null;
  const u = entree({ autocomplete: 'off', class: 'input' }), mdp = entree({ type: 'password', autocomplete: 'new-password' });
  if (typ.transport === 'snmp') {
    if (versionSnmp === '2c') {
      const com = entree({ type: 'password', autocomplete: 'new-password', class: 'input mono' });
      ajouter(z.el, champ(t('cible.communaute'), com, garde || t('cible.communaute_aide')));
      z.lire = () => (com.value ? { communaute: com.value } : null);
      z.complet = () => !!com.value;
      return z;
    }
    const sAuth = choix(AUTH_SNMP.map(a => [a, a.toUpperCase() + (a === 'md5' ? ' — ' + t('cible.md5_deconseille') : a === 'sha' ? ' (SHA-1)' : '')]), 'sha256');
    const aMdp = entree({ type: 'password', autocomplete: 'new-password' });
    const sPriv = choix([['aes', t('cible.priv_aes')], ['aucun', t('cible.priv_aucun')]], 'aes');
    const pMdp = entree({ type: 'password', autocomplete: 'new-password' });
    const zP = champ(t('cible.priv_mdp'), pMdp, garde || t('cible.priv_mdp_aide'));
    const zSansPriv = h('div', { class: 'note note-warn', hidden: true }, ic('alert'), h('span', null, h('b', null, t('cible.priv_aucun_avert'))));
    sPriv.addEventListener('change', () => { zP.hidden = sPriv.value === 'aucun'; zSansPriv.hidden = sPriv.value !== 'aucun'; });
    ajouter(z.el, champ(t('cible.utilisateur_usm'), u, t('cible.utilisateur_usm_aide')),
      h('div', { class: 'form-2' }, champ(t('cible.auth_protocole'), sAuth, t('cible.auth_protocole_aide')), champ(t('cible.auth_mdp'), aMdp, garde || t('cible.auth_mdp_aide'))),
      h('div', { class: 'form-2' }, champ(t('cible.priv_protocole'), sPriv, t('cible.priv_protocole_aide')), zP), zSansPriv);
    z.lire = () => (u.value.trim() || aMdp.value ? Object.assign({ utilisateur: u.value.trim(), auth_protocole: sAuth.value, auth_mdp: aMdp.value, priv_protocole: sPriv.value }, sPriv.value === 'aes' && pMdp.value ? { priv_mdp: pMdp.value } : {}) : null);
    z.complet = () => !!(u.value.trim() && aMdp.value.length >= 8 && (sPriv.value === 'aucun' || pMdp.value.length >= 8));
    z.erreur = () => t('cible.err_ident_snmp');
    return z;
  }
  if (typ.transport === 'ssh') {
    const cle = h('textarea', { class: 'input mono', rows: 4, spellcheck: false }), phrase = entree({ type: 'password', autocomplete: 'new-password' });
    ajouter(z.el, h('div', { class: 'form-2' }, champ(t('cible.utilisateur'), u, t('cible.utilisateur_ssh_aide')), champ(t('cible.mdp'), mdp, garde || t('cible.mdp_ssh_aide'))),
      champ(t('cible.cle_privee'), cle, garde || t('cible.cle_privee_aide')), champ(t('cible.phrase'), phrase, t('cible.phrase_aide')));
    z.lire = () => (u.value.trim() || mdp.value || cle.value.trim() ? Object.assign({ utilisateur: u.value.trim() }, mdp.value ? { mot_de_passe: mdp.value } : {}, cle.value.trim() ? { cle_privee: cle.value.trim() + '\n' } : {}, phrase.value ? { phrase: phrase.value } : {}) : null);
    z.complet = () => !!(u.value.trim() && (mdp.value || cle.value.trim()));
    return z;
  }
  if (typ.id === 'proxmox') {
    const mode = choix([['jeton', t('cible.m_jeton')], ['mdp', t('cible.m_mdp')]], 'jeton');
    const jid = entree({ class: 'input mono' }), jet = entree({ type: 'password', autocomplete: 'new-password', class: 'input mono' });
    const zJ = h('div', { class: 'form-2' }, champ(t('cible.jeton_id'), jid, t('cible.jeton_id_aide')), champ(t('cible.jeton'), jet, garde || t('cible.jeton_aide')));
    const zM = h('div', { class: 'form-2', hidden: true }, champ(t('cible.utilisateur'), u, t('cible.utilisateur_aide_proxmox')), champ(t('cible.mdp'), mdp, garde || t('cible.mdp_aide')));
    mode.addEventListener('change', () => { zJ.hidden = mode.value !== 'jeton'; zM.hidden = mode.value === 'jeton'; });
    ajouter(z.el, champ(t('cible.m_auth'), mode), zJ, zM);
    z.lire = () => (mode.value === 'jeton' ? (jid.value.trim() || jet.value ? { jeton_id: jid.value.trim(), jeton: jet.value } : null) : (u.value.trim() || mdp.value ? { utilisateur: u.value.trim(), mot_de_passe: mdp.value } : null));
    z.complet = () => (mode.value === 'jeton' ? !!(jid.value.trim() && jet.value) : !!(u.value.trim() && mdp.value));
    return z;
  }
  ajouter(z.el, h('div', { class: 'form-2' }, champ(t('cible.utilisateur'), u, aCle('cible.utilisateur_aide_' + typ.id) ? t('cible.utilisateur_aide_' + typ.id) : t('cible.utilisateur_aide')), champ(t('cible.mdp'), mdp, garde || t('cible.mdp_aide'))));
  z.lire = () => (u.value.trim() || mdp.value ? { utilisateur: u.value.trim(), mot_de_passe: mdp.value } : null);
  z.complet = () => !!(u.value.trim() && mdp.value);
  return z;
}
/* ajout guidé : 1. type → 2. adresse et options → 3. identité (relever, approuver) → 4. identifiants et première
   collecte ; fichier importé : 1 → 2 (nom, plateforme) puis fenêtre d'import */
function assistantCible(ty) {
  const dl = fenetre(t('cible.ajout_titre'), { large: true });
  const etat = { etape: 0, typ: null, cible: null, options: {} };
  const corps = h('div', { class: 'assistant' });
  const frise = h('ol', { class: 'frise' });
  const zone = h('div', { class: 'assistant-zone' });
  ajouter(corps, frise, zone);
  put(dl.el, corps);
  const ETAPES = () => (etat.typ && etat.typ.id === 'import' ? ['cible.e_type', 'cible.e_import'] : ['cible.e_type', 'cible.e_adresse', 'cible.e_identite', 'cible.e_identifiants']);
  const dessinerFrise = () => put(frise, ETAPES().map((k, i) => h('li', { class: i === etat.etape ? 'cur' : i < etat.etape ? 'fait' : '', 'aria-current': i === etat.etape ? 'step' : null }, h('span', { class: 'n' }, i < etat.etape ? ic('check') : String(i + 1)), t(k))));
  const v2c = () => etat.typ && etat.typ.transport === 'snmp' && String((etat.cible || {}).options && etat.cible.options.snmp_version) === '2c';
  function etape1() {
    etat.etape = 0; dessinerFrise();
    const ORDRE = ['vsphere', 'proxmox', 'xapi', 'ssh_linux', 'redfish', 'snmp', 'ssh_switch'];
    const rang = x => (ORDRE.indexOf(x.id) < 0 ? ORDRE.length + (x.id === 'import' ? 1 : 0) : ORDRE.indexOf(x.id));
    const cartes = [...ty.types].sort((a, b) => rang(a) - rang(b)).map(x => h('button', { type: 'button', class: 'svc' + (x.id === 'import' ? ' svc-import' : ''), onclick: () => { etat.typ = x; etat.cible = null; x.id === 'import' ? etapeImport() : etape2(); } },
      ic(x.id === 'import' ? 'upload' : ICONE_PLATEFORME[x.plateformes[0]] || 'autre'),
      h('span', { class: 'svc-txt' }, h('b', null, libType(x.id)), h('span', null, aCle('type.' + x.id + '_d') ? t('type.' + x.id + '_d') : x.plateformes.map(libPlateforme).join(', '))),
      x.port ? h('span', { class: 'svc-port mono' }, String(x.port)) : null,
      h('span', { class: 'pill svc-api ' + (x.transport === 'aucun' ? '' : 'pill-ok') }, t('cible.par_' + (['tls', 'ssh', 'snmp'].includes(x.transport) ? x.transport : 'fichier')))));
    put(zone, h('p', { class: 'wiz-lead' }, t('cible.type_lead')), h('div', { class: 'services' }, cartes), h('div', { class: 'btn-ligne' }, bouton(t('commun.annuler'), { cls: 'btn-ghost', onclick: () => dl.fermer() })));
    setTimeout(() => { const b = $('.svc', zone); if (b) b.focus(); }, 30);
  }
  function enTeteType() { return h('div', { class: 'svc-choisi' }, ic(etat.typ.id === 'import' ? 'upload' : ICONE_PLATEFORME[etat.typ.plateformes[0]] || 'autre'), h('b', null, libType(etat.typ.id)), h('span', { class: 'faible' }, aCle('type.' + etat.typ.id + '_d') ? t('type.' + etat.typ.id + '_d') : '')); }
  function etape2() {
    etat.etape = 1; dessinerFrise();
    const x = etat.typ;
    const err = erreurForm();
    const prec = etat.cible || {};
    const iHote = entree({ class: 'input mono', required: true, value: prec.hote || '' });
    const iPort = entree({ type: 'number', min: 1, max: 65535, value: prec.port || x.port || '' });
    const iNom = entree({ maxLength: 80, value: prec.nom || '' });
    const sPlat = choix(x.plateformes.map(p => [p, libPlateforme(p)]), prec.plateforme || x.plateformes[0]);
    const opts = champsOptions(x, prec.options || {});
    let nomTouche = !!prec.nom;
    iNom.addEventListener('input', () => { nomTouche = true; });
    iHote.addEventListener('input', () => { if (!nomTouche) iNom.value = iHote.value.trim(); });
    const suivant = bouton(t('commun.suivant'), { ico: 'chev-r', cls: 'btn-primary', type: 'submit' });
    const form = h('form', { class: 'form-pile', novalidate: true }, enTeteType(),
      h('div', { class: 'form-3' }, champ(t('cible.hote'), iHote, t('cible.hote_aide')), champ(t('cible.port'), iPort, t('cible.port_aide', { p: x.port || '—' })), champ(t('cible.nom'), iNom, t('cible.nom_aide'))),
      x.plateformes.length > 1 ? champ(t('col.plateforme'), sPlat) : null,
      opts.el.childNodes.length ? h('fieldset', { class: 'groupe' }, h('legend', null, t('cible.options')), opts.el) : null,
      err, h('div', { class: 'btn-ligne' }, bouton(t('commun.precedent'), { ico: 'chev-l', cls: 'btn-ghost', onclick: etape1 }), suivant));
    form.addEventListener('submit', ev => {
      ev.preventDefault();
      const hote = iHote.value.trim(), port = iPort.value ? Number(iPort.value) : null;
      if (!/^[A-Za-z0-9:.[\]-]{1,253}$/.test(hote)) { err.textContent = t('cible.err_hote'); iHote.focus(); return; }
      if (port !== null && (!Number.isInteger(port) || port < 1 || port > 65535)) { err.textContent = t('cible.err_port'); iPort.focus(); return; }
      const ev2 = opts.valider ? opts.valider() : null;
      if (ev2) { err.textContent = ev2; return; }
      if (x.transport === 'snmp' && opts.version() === '2c' && !opts.v2cAccepte()) { err.textContent = t('cible.err_v2c'); return; }
      etat.cible = { nom: iNom.value.trim() || hote, type: x.id, plateforme: sPlat.value, hote, port, options: opts.lire() };
      etape3();
    });
    put(zone, form);
    setTimeout(() => iHote.focus(), 30);
  }
  function etape3() {
    etat.etape = 2; dessinerFrise();
    const x = etat.typ, c = etat.cible;
    const err = erreurForm();
    const tls = x.transport === 'tls';
    const suivant = bouton(t('commun.suivant'), { ico: 'chev-r', cls: 'btn-primary', type: 'submit' });
    const precedent = bouton(t('commun.precedent'), { ico: 'chev-l', cls: 'btn-ghost', onclick: etape2 });
    if (v2c()) {
      const form = h('form', { class: 'form-pile', novalidate: true }, enTeteType(), h('div', { class: 'cible-resume mono' }, c.hote + (c.port ? ':' + c.port : '')),
        h('div', { class: 'note note-danger' }, ic('alert'), h('span', null, h('b', null, t('cible.v2c_sans_identite')), ' ', t('cible.v2c_sans_identite_detail'))),
        err, h('div', { class: 'btn-ligne' }, precedent, suivant));
      form.addEventListener('submit', ev => { ev.preventDefault(); delete c.empreinte; delete c.cle_hote; delete c.moteur_snmp; etape4(); });
      put(zone, form);
      return;
    }
    const sVerif = choix([['epingle', t('cible.v_epingle_long')], ['autorite', t('cible.v_autorite_long')]], 'epingle');
    const taPem = h('textarea', { class: 'input mono', rows: 4 });
    const zPem = champ(t('cible.autorites_pem'), taPem, t('cible.autorites_pem_aide'));
    const appro = blocApprobation(() => api('/api/v1/targets/read-identity', { method: 'POST', body: c }));
    const maj = () => { zPem.hidden = sVerif.value !== 'autorite'; appro.el.hidden = tls && sVerif.value !== 'epingle'; };
    sVerif.addEventListener('change', maj); maj();
    const form = h('form', { class: 'form-pile', novalidate: true }, enTeteType(),
      h('div', { class: 'cible-resume mono' }, c.hote + (c.port ? ':' + c.port : '')),
      h('p', { class: 'wiz-lead' }, t('cible.identite_lead_' + x.transport)),
      tls ? champ(t('cible.verification'), sVerif, t('cible.verification_aide')) : null, tls ? zPem : null, appro.el,
      err, h('div', { class: 'btn-ligne' }, precedent, suivant));
    form.addEventListener('submit', ev => {
      ev.preventDefault();
      err.textContent = '';
      delete c.empreinte; delete c.cle_hote; delete c.autorites_pem; delete c.moteur_snmp;
      if (tls && sVerif.value === 'autorite') {
        if (!taPem.value.includes('-----BEGIN CERTIFICATE-----')) { err.textContent = t('cible.err_pem'); taPem.focus(); return; }
        c.verification = 'autorite'; c.autorites_pem = taPem.value.trim();
      } else {
        if (!appro.relevee()) { err.textContent = t('cible.err_relever'); return; }
        const id = appro.approuvee();
        if (!id) { err.textContent = t('cible.err_approuver'); return; }
        if (tls) { c.verification = 'epingle'; c.empreinte = id.empreinte; } else if (x.transport === 'ssh') c.cle_hote = id.empreinte; else c.moteur_snmp = id.moteur;
      }
      etape4();
    });
    put(zone, form);
  }
  function etape4() {
    etat.etape = 3; dessinerFrise();
    const c = etat.cible;
    const err = erreurForm();
    const ids = champsIdentifiants(etat.typ, false, v2c() ? '2c' : '3');
    const bt = bouton(t('cible.ajouter_collecter'), { ico: 'check', cls: 'btn-primary', type: 'submit' });
    const approuvee = c.cle_hote || (c.moteur_snmp ? groupes2(c.moteur_snmp).slice(0, 23) + '…' : c.empreinte ? groupes2(c.empreinte).slice(0, 23) + '…' : null);
    const form = h('form', { class: 'form-pile', novalidate: true }, enTeteType(),
      v2c() ? h('div', { class: 'resultat attention' }, ic('alert'), h('span', null, h('b', null, t('cible.id_v2c')))) :
        h('div', { class: 'resultat ok' }, ic('lock'), h('span', null, h('b', null, t('cible.identite_approuvee')), ' ', approuvee ? mono(approuvee) : t('cible.id_autorite'))),
      h('p', { class: 'wiz-lead' }, t('cible.ident_lead')), ids.el,
      h('div', { class: 'note' }, ic('info'), h('span', null, t('cible.ident_note'))),
      err, h('div', { class: 'btn-ligne' }, bouton(t('commun.precedent'), { ico: 'chev-l', cls: 'btn-ghost', onclick: etape3 }), bt));
    form.addEventListener('submit', ev => {
      ev.preventDefault();
      if (!ids.complet()) { err.textContent = ids.erreur ? ids.erreur() : t('cible.err_ident'); return; }
      creer(Object.assign({}, c, { identifiants: ids.lire() }), bt, err, true);
    });
    put(zone, form);
    setTimeout(() => { const i = $('input, select', form); if (i) i.focus(); }, 30);
  }
  function etapeImport() {
    etat.etape = 1; dessinerFrise();
    const err = erreurForm();
    const iNom = entree({ maxLength: 80 });
    const sPlat = choix(PLATEFORMES.map(p => [p, libPlateforme(p)]), 'hyperv');
    const noteKartovia = h('div', { class: 'note note-ka' }, ic('dossier'), h('span', null, t('cible.import_kartovia')));
    sPlat.addEventListener('change', () => noteKartovia.classList.toggle('note-choisie', sPlat.value === 'autre'));
    const bt = bouton(t('cible.ajouter'), { ico: 'check', cls: 'btn-primary', type: 'submit' });
    const form = h('form', { class: 'form-pile', novalidate: true }, enTeteType(), h('p', { class: 'wiz-lead' }, t('cible.import_lead')),
      h('div', { class: 'form-2' }, champ(t('cible.nom'), iNom, t('cible.nom_import_aide')), champ(t('col.plateforme'), sPlat, t('cible.plateforme_import_aide'))),
      h('div', { class: 'note' }, ic('info'), h('span', null, t('cible.import_note'))),
      noteKartovia,
      err, h('div', { class: 'btn-ligne' }, bouton(t('commun.precedent'), { ico: 'chev-l', cls: 'btn-ghost', onclick: etape1 }), bt));
    form.addEventListener('submit', ev => {
      ev.preventDefault();
      if (!iNom.value.trim()) { err.textContent = t('cible.err_nom'); iNom.focus(); return; }
      creer({ nom: iNom.value.trim(), type: 'import', plateforme: sPlat.value }, bt, err, false);
    });
    put(zone, form);
    setTimeout(() => iNom.focus(), 30);
  }
  async function creer(c, bt, err, collecter) {
    const cree = await envoyer(bt, err, () => api('/api/v1/targets', { method: 'POST', body: c }));
    if (!cree) return;
    if (!collecter) { dl.fermer(); toast(t('cible.creee', { c: cree.nom })); router(); dialogueImport(cree, ty); return; }
    put(zone, h('div', { class: 'dlg-pad' }, chargement(), h('p', { class: 'faible' }, t('cible.collecte_en_cours', { c: cree.nom }))));
    let r;
    try { r = await api(`/api/v1/run/${cree.id}`, { method: 'POST', body: {} }); } catch (e) { r = { etat: 'erreur', detail: e.message }; }
    const ok = r.etat === 'ok';
    put(zone, h('div', { class: 'form-pile' },
      h('div', { class: 'resultat ' + (ok ? 'ok' : 'attention') }, ic(ok ? 'check' : 'alert'), h('span', null, h('b', null, t('cible.creee', { c: cree.nom })), ' ',
        ok ? resumeTotaux(r.totaux) : t('cible.collecte_ko_court', { e: r.erreur_cle ? libErreur(r.erreur_cle) : r.detail }))),
      h('div', { class: 'btn-ligne' }, bouton(t('cible.autre'), { ico: 'plus', onclick: () => { etat.cible = null; etape1(); } }),
        ok ? h('a', { class: 'btn', href: ancre('objects', { cible: cree.id }), onclick: () => dl.fermer() }, ic('inventaire'), t('cible.voir_objets')) : null,
        bouton(t('commun.fermer'), { cls: 'btn-primary', onclick: () => { dl.fermer(); rafraichirCompteurs(); router(); } }))));
  }
  etape1();
}
function dialogueModifierCible(c, ty) {
  const dl = fenetre(t('cible.modif_titre', { c: c.nom }), { large: true });
  const err = erreurForm();
  const typ = ty.types.find(x => x.id === c.type) || { id: c.type, transport: c.cle_hote ? 'ssh' : 'tls', plateformes: [c.plateforme] };
  const reseau = c.type !== 'import';
  const iNom = entree({ value: c.nom, maxLength: 80 }), iHote = entree({ value: c.hote || '', class: 'input mono' }), iPort = entree({ type: 'number', min: 1, max: 65535, value: c.port || '' });
  const sPlat = choix((c.type === 'import' ? PLATEFORMES : typ.plateformes).map(p => [p, libPlateforme(p)]), c.plateforme);
  const cActif = caseACocher(t('cible.actif_lib'), c.actif);
  const opts = reseau ? champsOptions(typ, c.options || {}) : null;
  const vInit = String((c.options || {}).snmp_version || '3');
  const zIds = h('div');
  let ids = null;
  const dessinerIds = () => { ids = reseau ? champsIdentifiants(typ, c.identifiants, opts && opts.version ? opts.version() : '3') : null; if (ids) put(zIds, ids.el); };
  dessinerIds();
  const lireBase = () => Object.assign({ nom: iNom.value.trim(), plateforme: sPlat.value, actif: cActif.input.checked }, reseau ? { options: Object.assign({}, c.options || {}, opts.lire()) } : {});
  const appro = reseau ? blocApprobation(() => api('/api/v1/targets/read-identity', { method: 'POST', body: Object.assign({ type: c.type, hote: iHote.value.trim(), port: Number(iPort.value) || null }, lireBase()) })) : null;
  const zIdent = reseau ? h('fieldset', { class: 'groupe', hidden: true }, h('legend', null, t('cible.nouvelle_identite')),
    h('div', { class: 'note note-danger' }, ic('alert'), h('b', null, t('cible.ident_effaces'))), appro.el) : null;
  const relire = caseACocher(t('cible.relire_identite'), false);
  const v2cMaintenant = () => typ.transport === 'snmp' && opts.version() === '2c';
  const change = () => reseau && (iHote.value.trim() !== (c.hote || '') || String(Number(iPort.value) || '') !== String(c.port || '') || (typ.transport === 'snmp' && opts.version() !== vInit));
  const maj = () => { if (!reseau) return; const ch = (change() || relire.input.checked) && !v2cMaintenant(); zIdent.hidden = !ch; if (ch) appro.reinitialiser(); };
  if (reseau) {
    iHote.addEventListener('change', maj); iPort.addEventListener('change', maj); relire.input.addEventListener('change', maj);
    if (opts.selectVersion) opts.selectVersion.addEventListener('change', () => { maj(); dessinerIds(); });
  }
  const bt = h('button', { class: 'btn btn-primary', type: 'submit' }, ic('check'), t('commun.enregistrer'));
  const form = h('form', { class: 'form-pile', novalidate: true },
    h('div', { class: 'svc-choisi' }, ic(ICONE_PLATEFORME[c.plateforme] || 'autre'), h('b', null, libType(c.type)), pastilleIdentite(c)),
    h('div', { class: 'form-3' }, champ(t('cible.nom'), iNom), reseau ? champ(t('cible.hote'), iHote) : null, reseau ? champ(t('cible.port'), iPort) : null),
    h('div', { class: 'form-3' }, champ(t('col.plateforme'), sPlat), h('div', { class: 'champ champ-case' }, cActif.el)),
    reseau && opts.el.childNodes.length ? h('fieldset', { class: 'groupe' }, h('legend', null, t('cible.options')), opts.el) : null,
    reseau ? h('div', { class: 'note note-warn' }, ic('alert'), h('b', null, t('cible.modif_avert'))) : null,
    reseau && !(typ.transport === 'snmp' && vInit === '2c') ? relire.el : null, zIdent,
    reseau ? h('fieldset', { class: 'groupe' }, h('legend', null, t('cible.e_identifiants')), h('p', { class: 'aide' }, c.identifiants ? t('cible.ident_garde_long') : h('span', { class: 'warn-txt' }, t('cible.ident_non'))), zIds) : null,
    err, h('div', { class: 'btn-ligne' }, bouton(t('commun.annuler'), { cls: 'btn-ghost', onclick: () => dl.fermer() }), bt));
  form.addEventListener('submit', ev => {
    ev.preventDefault();
    const corps = lireBase();
    if (!corps.nom) { err.textContent = t('cible.err_nom'); iNom.focus(); return; }
    if (reseau) {
      corps.hote = iHote.value.trim(); corps.port = Number(iPort.value) || null;
      const ev2 = opts.valider ? opts.valider() : null;
      if (ev2) { err.textContent = ev2; return; }
      if (v2cMaintenant() && !opts.v2cAccepte()) { err.textContent = t('cible.err_v2c'); return; }
      if (!zIdent.hidden) {
        const id = appro.approuvee();
        if (!id) { err.textContent = appro.relevee() ? t('cible.err_approuver') : t('cible.err_relever'); return; }
        if (typ.transport === 'ssh') corps.cle_hote = id.empreinte;
        else if (typ.transport === 'snmp') corps.moteur_snmp = id.moteur;
        else { corps.empreinte = id.empreinte; corps.verification = 'epingle'; }
      }
      const nouveaux = ids.lire();
      if (nouveaux) { if (!ids.complet()) { err.textContent = ids.erreur ? ids.erreur() : t('cible.err_ident'); return; } corps.identifiants = nouveaux; }
    }
    envoyer(bt, err, async () => {
      const r = await api('/api/v1/targets/' + c.id, { method: 'PUT', body: corps });
      toast(c.identifiants && !r.identifiants ? t('cible.modifiee_sans_ident', { c: r.nom }) : t('cible.modifiee', { c: r.nom }), c.identifiants && !r.identifiants);
      dl.fermer(); router();
    });
  });
  put(dl.el, form);
}

/* ================================================================== 8. Export (#/export) */
async function ecranExport(params) {
  const ty = await types();
  const typesConnus = Object.keys(ty.objets || {}).sort((a, b) => ORDRE_OBJETS.indexOf(a) - ORDRE_OBJETS.indexOf(b));
  const sType = choix([['', t('ob.tous_types')], ...typesConnus.map(x => [x, libObjet(x)])], params.get('type') || '');
  const nom = 'exp-format';
  const radio = (v, ico, titre, aide, coche) => h('label', { class: 'radio-carte' }, h('input', { type: 'radio', name: nom, value: v, checked: coche }), h('span', null, h('b', null, ic(ico), ' ', titre), h('span', { class: 'aide' }, aide)));
  const bt = bouton(t('exp.telecharger'), { ico: 'download', cls: 'btn-primary' });
  const form = h('div', { class: 'form-pile' },
    h('fieldset', { class: 'groupe' }, h('legend', null, t('exp.format')), h('div', { class: 'radios' }, radio('csv', 'file', t('exp.csv'), t('exp.csv_aide'), true), radio('json', 'export', t('exp.json'), t('exp.json_aide'), false))),
    champ(t('exp.type'), sType, t('exp.type_aide')),
    h('div', { class: 'note' }, ic('info'), h('span', null, t('exp.note'))),
    h('div', { class: 'btn-ligne btn-ligne-g' }, bt));
  bt.addEventListener('click', () => {
    const f = ($(`input[name="${nom}"]:checked`, form) || {}).value || 'csv';
    const q = new URLSearchParams({ format: f, langue: LANGUE });
    if (sType.value) q.set('type', sType.value);
    telecharger(bt, '/api/v1/export?' + q.toString(), `kompendo.${f}`);
  });
  return { node: h('div', { class: 'page' }, entete(t('nav.export'), t('exp.sous')), h('div', { class: 'grille grille-export' }, carte(t('exp.titre_carte'), 'export', form), carte(t('exp.contenu'), 'info', h('dl', { class: 'champs' },
    h('dt', null, t('exp.csv')), h('dd', null, t('exp.contenu_csv')), h('dt', null, t('exp.json')), h('dd', null, t('exp.contenu_json')))))) };
}

/* ================================================================== 9. Réglages (#/settings) */
const REGLAGES = [
  ['collecte', 'collecte', [['intervalle_collecte_h', 1, 720], ['delai_connexion_s', 2, 120]]],
  ['correlation', 'cable', [['macs_max_port', 1, 64]]],
  ['conservation', 'history', [['conservation_jours', 30, 3650], ['oubli_disparus_jours', 1, 3650], ['quota_cible_mio', 16, 1048576]]],
  ['alertes', 'alert', [['alerte_disparitions', 1, 100000], ['alerte_cible_muette_h', 1, 8760]]],
];
async function ecranReglages(params, signal) {
  const r = await api('/api/v1/settings', { signal });
  const err = erreurForm();
  const champs = {};
  const cartes = REGLAGES.map(([id, ico, liste]) => carte(t('reg.c_' + id), ico, h('div', { class: 'form-pile' }, liste.map(([k, a, b]) => {
    const i = entree({ type: 'number', min: a, max: b, value: r[k], class: 'input input-court' });
    champs[k] = [i, a, b];
    return champ(t('reg.' + k), i, t('reg.' + k + '_aide') + ' ' + t('reg.bornes', { a: nf(a), b: nf(b) }));
  }))));
  const bt = h('button', { class: 'btn btn-primary', type: 'submit' }, ic('check'), t('commun.enregistrer'));
  const form = h('form', { class: 'form-pile', novalidate: true }, h('div', { class: 'grille grille-reglages' }, cartes), err, h('div', { class: 'btn-ligne btn-ligne-g' }, bt));
  form.addEventListener('submit', ev => {
    ev.preventDefault();
    const corps = {};
    for (const [k, [i, a, b]] of Object.entries(champs)) {
      const v = Number(i.value);
      if (i.value === '' || !Number.isInteger(v) || v < a || v > b) { err.textContent = t('reg.err_borne', { c: t('reg.' + k), a: nf(a), b: nf(b) }); i.setAttribute('aria-invalid', 'true'); i.focus(); return; }
      i.removeAttribute('aria-invalid');
      corps[k] = v;
    }
    envoyer(bt, err, async () => { await api('/api/v1/settings', { method: 'PUT', body: corps }); toast(t('reg.enregistres')); rafraichirCompteurs(); });
  });
  return { node: h('div', { class: 'page' }, entete(t('reg.titre'), t('reg.sous')), form) };
}

/* ================================================================== 10. Dossiers d'exploitation : outils communs
   Un dossier = un modèle (chapitres) appliqué à un périmètre de sources, régénéré selon sa planification ; chaque
   génération dont le contenu a changé crée une version figée (contenu structuré gardé en base, Word et PDF rendus à
   la demande). L'aperçu dessine ce contenu structuré (blocs para / sous_titre / liste / note / tableau / figure /
   empreinte) en nœuds DOM : texte par textContent, schémas par createElementNS à partir des primitives rect / texte /
   ligne (jamais de SVG reçu injecté). */
const MODES_PLANIF = ['changement', 'quotidien', 'hebdomadaire', 'mensuel', 'manuel'];
const MODES_ECHEANCE = ['quotidien', 'hebdomadaire', 'mensuel'];
const DECL_VERSION = ['changement', 'planifie', 'manuel'];
const ONGLETS_DOSSIER = ['versions', 'apercu', 'differences', 'reglages'];
const CHAMPS_GARDE = ['titre', 'sous_titre', 'organisation', 'auteur', 'classification', 'mention'];
const PLAT_CHAPITRES = ['clusters', 'hotes', 'vm', 'conteneurs', 'stockage', 'reseau_virtuel'];
const ICONE_CHAPITRE = { texte: 'texte', synthese: 'dash', sources: 'target', clusters: 'o-cluster', hotes: 'o-hote', vm: 'o-vm', conteneurs: 'o-conteneur', stockage: 'o-datastore', reseau_virtuel: 'o-commutateur', reseau_physique: 'switch', vlans: 'o-vlan', cablage: 'cable', materiel: 'o-serveur', baies: 'o-baie', schema: 'schema', changements: 'history', annexe: 'info' };
const LIGNES_APERCU = 300;          // lignes montrées par tableau dans l'aperçu (le fichier Word / PDF les a toutes)
const LIGNES_DIFF = 200;            // lignes montrées par liste de différences (le rapport Word / PDF en a davantage)

function lireJson(v) {
  if (v && typeof v === 'object') return v;
  if (typeof v !== 'string' || !v) return {};
  try { const x = JSON.parse(v); return x && typeof x === 'object' ? x : {}; } catch (e) { return {}; }
}
function allerA(a) { if (location.hash === a) router(); else location.hash = a; }
function libLangueDoc(l) { return t(l === 'en' ? 'dos.l_en' : 'dos.l_fr'); }
function libDeclVersion(d) { return DECL_VERSION.includes(d) ? t('dver.' + d) : String(d || '—'); }
const heureLib = hh => `${p2(Number(hh) || 0)}:00`;
function libPlanif(p) {
  const x = Object.assign({ mode: 'changement', heure: 6, jour: 1, toujours: false }, p || {});
  const hr = heureLib(x.heure);
  let lib;
  if (x.mode === 'quotidien') lib = t('pl.l_quotidien', { h: hr });
  else if (x.mode === 'hebdomadaire') lib = t('pl.l_hebdomadaire', { j: t('jour.' + Math.min(7, Math.max(1, Number(x.jour) || 1))), h: hr });
  else if (x.mode === 'mensuel') lib = t('pl.l_mensuel', { j: Number(x.jour) === 1 ? t('pl.premier') : nf(Number(x.jour) || 1), h: hr });
  else if (x.mode === 'manuel') lib = t('pl.l_manuel');
  else lib = t('pl.l_changement');
  return x.toujours && MODES_ECHEANCE.includes(x.mode) ? `${lib} ${t('pl.l_toujours')}` : lib;
}
function libProchaine(d) {
  const m = (d.planification || {}).mode || 'changement';
  if (!d.actif) return t('dos.p_inactif');
  if (m === 'manuel') return t('dos.p_manuel');
  if (m === 'changement') return t('dos.p_changement');
  return d.prochaine ? t('dos.p_le', { d: fmtDateHeure(d.prochaine), r: relatif(d.prochaine) }) : '—';
}
function pastilleDossier(d) {
  if (d.erreur) return h('span', { class: 'pill pill-danger', title: d.erreur }, ic('alert'), t('dos.e_erreur'));
  if (!d.actif) return h('span', { class: 'pill' }, ic('moins-cercle'), t('dos.e_inactif'));
  if (!d.versions) return h('span', { class: 'pill pill-warn' }, ic('clock'), t('dos.e_jamais'));
  return h('span', { class: 'pill pill-ok', title: d.derniere_verification ? t('dos.verifie_le', { d: fmtDateHeure(d.derniere_verification) }) : null }, ic('check'), t('dos.e_ok'));
}
/* résumé des changements d'une version par rapport à la précédente (lignes, chapitres, textes, schémas) */
function resumeVersion(r) {
  const x = lireJson(r);
  if (!Object.keys(x).length) return h('span', { class: 'faible petit' }, t('ver.premiere'));
  const n = k => Number(x[k]) || 0;
  const ch = n('ca') + n('cr') + n('cm');
  const pill = (cls, ico, lib, titre) => h('span', { class: 'pill pill-sm nat ' + cls, title: titre }, ic(ico), lib);
  const morceaux = [
    n('la') ? pill('nat-ajout', 'plus-cercle', t('ver.r_la', { n: nf(n('la')) }), t('ver.r_la_t', { n: nf(n('la')) })) : null,
    n('lr') ? pill('nat-disparition', 'moins-cercle', t('ver.r_lr', { n: nf(n('lr')) }), t('ver.r_lr_t', { n: nf(n('lr')) })) : null,
    n('lm') ? pill('nat-modification', 'modif', t('ver.r_lm', { n: nf(n('lm')) }), t('ver.r_lm_t', { n: nf(n('lm')) })) : null,
    ch ? pill('nat-reapparition', 'sommaire', t('ver.r_ch', { n: nf(ch) }), t('ver.r_ch_t', { a: nf(n('ca')), r: nf(n('cr')), m: nf(n('cm')) })) : null,
    n('t') ? pill('nat-lien_ajout', 'texte', t('ver.r_t', { n: nf(n('t')) }), t('ver.r_t', { n: nf(n('t')) })) : null,
    n('s') ? pill('nat-lien_ajout', 'schema', t('ver.r_s', { n: nf(n('s')) }), t('ver.r_s', { n: nf(n('s')) })) : null,
  ].filter(Boolean);
  return morceaux.length ? h('span', { class: 'res-ver' }, morceaux) : h('span', { class: 'faible petit' }, t('ver.identique'));
}
function boutonsFichiers(did, n) {
  const b = (fmt, lib) => h('button', { type: 'button', class: 'btn btn-sm btn-fichier', title: t('dos.telecharger_fmt', { f: lib, n: nf(n) }), 'aria-label': t('dos.telecharger_fmt', { f: lib, n: nf(n) }),
    onclick: ev => telecharger(ev.currentTarget, `/api/v1/documents/${did}/versions/${n}/file?format=${fmt}`, `kompendo-v${n}.${fmt}`) }, ic('download'), lib);
  return h('span', { class: 'actions-ligne' }, b('docx', t('dos.word')), b('pdf', t('dos.pdf')));
}
async function genererDossier(btn, d, force = false) {
  btn.disabled = true;
  btn.classList.add('occupe');
  toast(t('dos.generation', { d: d.nom }));
  try {
    const r = await api(`/api/v1/documents/${d.id}/generate${force ? '?force=1' : ''}`, { method: 'POST', body: {} });
    if (r.cree) { K.inchange = null; toast(t('dos.genere', { d: d.nom, n: nf(r.version.numero) })); }
    else { K.inchange = { id: d.id, n: r.version.numero, quand: Date.now() }; toast(t('dos.inchange', { d: d.nom, n: nf(r.version.numero) })); }
    rafraichirCompteurs();
    router();
  } catch (e) { toast(e.message, true); } finally { btn.disabled = false; btn.classList.remove('occupe'); }
}
/* après « Générer maintenant » sans changement : proposer de forcer une nouvelle version */
function bandeauInchange(d, avecNom = false) {
  const x = K.inchange;
  if (!d || !x || x.id !== d.id || Date.now() - x.quand > 120000) return null;
  K.inchange = null;
  return h('div', { class: 'note note-bandeau note-action', role: 'status' }, ic('info'),
    h('span', { class: 'note-txt' }, h('b', null, avecNom ? t('dos.inchange_titre_de', { d: d.nom, n: nf(x.n) }) : t('dos.inchange_titre', { n: nf(x.n) })), ' ', t('dos.inchange_texte')),
    estOperateur() ? bouton(t('dos.forcer'), { ico: 'plus', cls: 'btn-sm', onclick: ev => genererDossier(ev.currentTarget, d, true) }) : null);
}
function actionsDossier(d) {
  const z = h('div', { class: 'actions-ligne' });
  if (estOperateur()) z.appendChild(h('button', { type: 'button', class: 'btn btn-sm', title: t('dos.generer'), 'aria-label': t('dos.generer_de', { d: d.nom }), onclick: ev => genererDossier(ev.currentTarget, d) }, ic('refresh')));
  if (d.derniere) z.appendChild(boutonsFichiers(d.id, d.derniere.numero));
  return z;
}

/* ================================================================== 10a. Liste des dossiers (#/documents) */
async function ecranDossiers(params, signal) {
  const [liste, modeles] = await Promise.all([api('/api/v1/documents', { signal }), api('/api/v1/templates', { signal })]);
  const nouveau = () => dialogueDossier(null, modeles);
  const actions = [h('a', { class: 'btn btn-ghost', href: '#/templates' }, ic('modele'), t('nav.modeles'))];
  if (estOperateur()) actions.push(bouton(t('dos.nouveau'), { ico: 'plus', cls: 'btn-primary', onclick: nouveau }));
  const ko = liste.filter(d => d.erreur).length;
  const bandeau = K.inchange ? bandeauInchange(liste.find(d => d.id === K.inchange.id), true) : null;
  const lignes = liste.map(d => ligneCliquable(ancre('document', { id: d.id }), [
    h('td', { class: 'td-nom' }, h('a', { class: 'obj-lien', href: ancre('document', { id: d.id }) }, ic('dossier', 'ico-ka'), h('span', null, d.nom)), h('div', { class: 'faible petit' }, t('dos.modele_de', { m: d.modele }))),
    h('td', { class: 'nowrap' }, libLangueDoc(d.langue)),
    h('td', { class: 'td-planif' }, libPlanif(d.planification), h('div', { class: 'faible petit' }, libProchaine(d))),
    h('td', { class: 'nowrap' }, d.derniere ? [h('b', null, t('dos.v_n', { n: nf(d.derniere.numero) })), h('div', { class: 'faible petit', title: fmtDateHeure(d.derniere.date) }, relatif(d.derniere.date))] : h('span', { class: 'faible' }, t('dos.aucune_version'))),
    h('td', { class: 'td-resver' }, d.derniere ? resumeVersion(d.derniere.resume) : h('span', { class: 'faible' }, '—')),
    h('td', null, pastilleDossier(d), d.erreur ? h('div', { class: 'danger-txt petit erreur-cible' }, d.erreur) : null),
    h('td', { class: 'td-actions' }, actionsDossier(d))], d.actif ? '' : 'inactive'));
  const table = h('div', { class: 'tbl-wrap' }, h('table', { class: 'tbl tbl-dossiers' }, h('caption', { class: 'sr-only' }, t('nav.dossiers')),
    h('thead', null, h('tr', null, [t('dos.c_dossier'), t('dos.c_langue'), t('dos.c_regeneration'), t('dos.c_derniere'), t('dos.c_changements'), t('col.etat')].map(x => h('th', { scope: 'col' }, x)), h('th', { scope: 'col' }, h('span', { class: 'sr-only' }, t('col.actions'))))),
    h('tbody', null, lignes)));
  const corps = liste.length ? [h('div', { class: 'card-body' }, h('p', { class: 'aide aide-zero' }, t('dos.liste_aide'))), h('div', { class: 'card-body flush' }, table)]
    : h('div', { class: 'card-body' }, videGrand('dossier', t('dos.vide_titre'), t('dos.vide_texte'), estOperateur() ? bouton(t('dos.nouveau'), { ico: 'plus', cls: 'btn-primary', onclick: nouveau }) : null));
  const page = h('div', { class: 'page' }, entete(t('nav.dossiers'), t('dos.sous', { n: nf(liste.length), k: nf(ko) }), actions), bandeau, h('section', { class: 'card' }, corps));
  return { node: page, monte: () => { if (params.get('nouveau') === '1' && estOperateur()) { remplacerAncre('#/documents'); nouveau(); } } };
}

/* formulaire d'un dossier (création et réglages) : nom, modèle, langue, périmètre, régénération, conservation, actif */
function formulaireDossier(d, modeles, cibles) {
  const x = d || { nom: '', modele_id: (modeles[0] || {}).id, langue: LANGUE, perimetre: [], planification: {}, conservation: 50, actif: true };
  const p = Object.assign({ mode: 'changement', heure: 6, jour: 1, toujours: false }, x.planification || {});
  const uid = Math.random().toString(36).slice(2, 8);
  const iNom = entree({ maxLength: 120, value: x.nom, required: true });
  const sMod = choix(modeles.map(m => [m.id, m.nom]), x.modele_id);
  const sLang = choix([['fr', t('dos.l_fr')], ['en', t('dos.l_en')]], x.langue);
  const rTout = h('input', { type: 'radio', name: 'per-' + uid, value: 'tout', checked: !(x.perimetre || []).length });
  const rChoix = h('input', { type: 'radio', name: 'per-' + uid, value: 'choix', checked: !!(x.perimetre || []).length });
  const cases = cibles.map(c => {
    const cb = h('input', { type: 'checkbox', value: String(c.id), checked: (x.perimetre || []).includes(c.id) });
    return { c, cb, el: h('label', { class: 'case case-source' }, cb, icPlateforme(c.plateforme), h('span', { class: 'cs-txt' }, h('b', null, c.nom), h('span', { class: 'faible petit' }, libPlateType(c)))) };
  });
  const errPer = h('div', { class: 'form-erreur', role: 'alert' });
  const zCases = h('div', { class: 'cases-sources', role: 'group', 'aria-label': t('dos.per_choix') }, cases.length ? cases.map(z => z.el) : vide(t('dos.per_aucune_source'), 'target'));
  const majPer = () => { zCases.hidden = !rChoix.checked; };
  [rTout, rChoix].forEach(r => r.addEventListener('change', majPer));
  majPer();
  const radio = (inp, titre, aide) => h('label', { class: 'radio-carte' }, inp, h('span', null, h('b', null, titre), h('span', { class: 'aide' }, aide)));
  const sMode = choix(MODES_PLANIF.map(m => [m, t('pl.m_' + m)]), p.mode);
  const sHeure = choix(Array.from({ length: 24 }, (_, i) => [i, heureLib(i)]), p.heure);
  const sJourS = choix([1, 2, 3, 4, 5, 6, 7].map(j => [j, t('jour.' + j)]), Math.min(7, p.jour));
  const sJourM = choix(Array.from({ length: 28 }, (_, i) => [i + 1, nf(i + 1)]), p.jour);
  const cToujours = caseACocher(t('pl.toujours'), p.toujours);
  const zMode = champ(t('pl.mode'), sMode, ' ');
  const aideMode = $('.aide', zMode);
  const zHeure = champ(t('pl.heure'), sHeure, t('pl.heure_aide'));
  const zJourS = champ(t('pl.jour_semaine'), sJourS);
  const zJourM = champ(t('pl.jour_mois'), sJourM, t('pl.jour_mois_aide'));
  const zToujours = h('div', { class: 'champ' }, cToujours.el, h('div', { class: 'aide' }, t('pl.toujours_aide')));
  const majMode = () => {
    const m = sMode.value, ech = MODES_ECHEANCE.includes(m);
    zHeure.hidden = !ech; zJourS.hidden = m !== 'hebdomadaire'; zJourM.hidden = m !== 'mensuel'; zToujours.hidden = !ech;
    aideMode.textContent = t('pl.d_' + m);
  };
  sMode.addEventListener('change', majMode);
  majMode();
  const iCons = entree({ type: 'number', min: 1, max: 1000, value: x.conservation, class: 'input input-court' });
  const cActif = caseACocher(t('dos.actif_lib'), x.actif);
  const el = h('div', { class: 'form-pile' },
    h('div', { class: 'form-3' }, champ(t('dos.nom'), iNom, t('dos.nom_aide')), champ(t('dos.modele'), sMod, t('dos.modele_aide')), champ(t('dos.langue'), sLang, t('dos.langue_aide'))),
    h('fieldset', { class: 'groupe' }, h('legend', null, t('dos.perimetre')),
      h('div', { class: 'radios' }, radio(rTout, t('dos.per_tout'), t('dos.per_tout_aide')), radio(rChoix, t('dos.per_choix'), t('dos.per_choix_aide'))), zCases, errPer),
    h('fieldset', { class: 'groupe' }, h('legend', null, t('dos.regeneration')), h('div', { class: 'form-3' }, zMode, zHeure, zJourS, zJourM), zToujours),
    h('div', { class: 'form-2' }, champ(t('dos.conservation'), iCons, t('dos.conservation_aide')), h('div', { class: 'champ champ-case' }, cActif.el, h('div', { class: 'aide' }, t('dos.actif_aide')))));
  const invalide = (i, zone, msg) => { zone.textContent = msg; if (i) { i.setAttribute('aria-invalid', 'true'); i.focus(); } return null; };
  function lire(err) {
    err.textContent = ''; errPer.textContent = '';
    [iNom, iCons].forEach(i => i.removeAttribute('aria-invalid'));
    const nom = iNom.value.trim();
    if (!nom) return invalide(iNom, err, t('dos.err_nom'));
    const perimetre = rChoix.checked ? cases.filter(z => z.cb.checked).map(z => z.c.id) : [];
    if (rChoix.checked && !perimetre.length) return invalide(cases[0] ? cases[0].cb : null, errPer, t('dos.err_perimetre'));
    const cons = Number(iCons.value);
    if (!Number.isInteger(cons) || cons < 1 || cons > 1000) return invalide(iCons, err, t('dos.err_conservation'));
    const m = sMode.value;
    const planification = { mode: m, heure: Number(sHeure.value), jour: m === 'hebdomadaire' ? Number(sJourS.value) : Number(sJourM.value), toujours: MODES_ECHEANCE.includes(m) && cToujours.input.checked };
    return { nom, modele_id: Number(sMod.value), langue: sLang.value, perimetre, planification, conservation: cons, actif: cActif.input.checked };
  }
  /* erreur du serveur rapprochée du champ concerné */
  function erreurServeur(e, err) {
    const msg = e.message || String(e);
    if (e.cle === 'dossier.doublon' || /nom du dossier/.test(msg)) return invalide(iNom, err, msg);
    if (/périmètre/.test(msg)) return invalide(null, errPer, msg);
    if (/conservation/.test(msg)) return invalide(iCons, err, msg);
    if (/planification/.test(msg)) return invalide(sMode, err, msg);
    err.textContent = msg;
    return null;
  }
  function verrouiller() { $$('input, select, textarea', el).forEach(i => { i.disabled = true; }); }
  return { el, lire, erreurServeur, verrouiller, focus: () => iNom.focus() };
}
async function dialogueDossier(d, modeles) {
  const dl = fenetre(d ? t('dos.modifier_titre', { d: d.nom }) : t('dos.nouveau_titre'), { large: true });
  put(dl.el, h('div', { class: 'dlg-pad' }, chargement()));
  let cibles;
  try { cibles = await api('/api/v1/targets'); } catch (e) { put(dl.el, h('div', { class: 'dlg-pad' }, blocErreur(e))); return; }
  const f = formulaireDossier(d, modeles, cibles);
  const err = erreurForm();
  const bt = h('button', { class: 'btn btn-primary', type: 'submit' }, ic('check'), d ? t('commun.enregistrer') : t('dos.creer'));
  const cGen = d ? null : caseACocher(t('dos.generer_apres'), true);
  const form = h('form', { class: 'form-pile', novalidate: true }, d ? null : h('p', { class: 'wiz-lead' }, t('dos.nouveau_lead')), f.el, cGen ? cGen.el : null, err,
    h('div', { class: 'btn-ligne' }, bouton(t('commun.annuler'), { cls: 'btn-ghost', onclick: () => dl.fermer() }), bt));
  form.addEventListener('submit', async ev => {
    ev.preventDefault();
    const corps = f.lire(err);
    if (!corps) return;
    bt.disabled = true;
    try {
      const r = await api(d ? `/api/v1/documents/${d.id}` : '/api/v1/documents', { method: d ? 'PUT' : 'POST', body: corps });
      dl.fermer();
      toast(t(d ? 'dos.enregistre' : 'dos.cree', { d: r.nom }));
      if (cGen && cGen.input.checked) {
        toast(t('dos.generation', { d: r.nom }));
        try { const g = await api(`/api/v1/documents/${r.id}/generate`, { method: 'POST', body: {} }); toast(t('dos.genere', { d: r.nom, n: nf(g.version.numero) })); } catch (e) { toast(e.message, true); }
      }
      rafraichirCompteurs();
      allerA(ancre('document', { id: r.id }));
    } catch (e) { if (!estAnnulation(e)) f.erreurServeur(e, err); } finally { bt.disabled = false; }
  });
  put(dl.el, form);
  setTimeout(() => f.focus(), 40);
}

/* ================================================================== 10b. Un dossier (#/document?id=&onglet=versions|apercu|differences|reglages) */
async function ecranDossier(params, signal) {
  const id = Number(params.get('id'));
  if (!Number.isInteger(id) || id < 1) throw new Error(t('dos.introuvable'));
  const [d, versions] = await Promise.all([api(`/api/v1/documents/${id}`, { signal }), api(`/api/v1/documents/${id}/versions`, { signal })]);
  const actif = ONGLETS_DOSSIER.includes(params.get('onglet')) ? params.get('onglet') : 'versions';
  const etat = { charges: {}, p: { v: params.get('v') || '', a: params.get('a') || '', b: params.get('b') || '', mesures: params.get('mesures') === '1' ? '1' : '' } };
  const ancreOnglet = o => ancre('document', Object.assign({ id, onglet: o === 'versions' ? '' : o }, o === 'apercu' ? { v: etat.p.v } : {}, o === 'differences' ? { a: etat.p.a, b: etat.p.b, mesures: etat.p.mesures } : {}));
  const charger = {
    versions: z => panneauVersions(z, d, versions, aller),
    apercu: z => panneauApercu(z, d, versions, etat, signal),
    differences: z => panneauDifferences(z, d, versions, etat, signal),
    reglages: z => panneauReglagesDossier(z, d, versions, signal),
  };
  function montrer(o) {
    remplacerAncre(ancreOnglet(o));
    if (!etat.charges[o]) { etat.charges[o] = true; charger[o](ob.panneaux[o]); }
  }
  /* vers un onglet avec des paramètres (aperçu d'une version, comparaison de deux versions) */
  function aller(o, extra) {
    Object.assign(etat.p, extra || {});
    if (etat.charges[o]) { etat.charges[o] = false; put(ob.panneaux[o]); }
    ob.choisir(o, true);
  }
  const ob = onglets('dos', [['versions', t('dos.o_versions'), 'history', versions.length], ['apercu', t('dos.o_apercu'), 'eye'], ['differences', t('dos.o_differences'), 'comparer'], ['reglages', t('dos.o_reglages'), 'edit']], actif, montrer);
  const der = versions[0];
  const actions = [];
  if (der) actions.push(h('span', { class: 'ph-fichiers' }, h('span', { class: 'faible petit' }, t('dos.v_n', { n: nf(der.numero) })), boutonsFichiers(id, der.numero)));
  if (estOperateur()) actions.push(bouton(t('dos.generer'), { ico: 'refresh', cls: 'btn-primary', onclick: ev => genererDossier(ev.currentTarget, d) }));
  const ph = h('div', { class: 'ph' }, h('div', { class: 'ph-txt' },
    h('a', { class: 'retour', href: '#/documents' }, ic('chev-l'), t('dos.retour')),
    h('div', { class: 'fiche-titre' }, h('span', { class: 'fiche-ico' }, ic('dossier')), h('h1', null, d.nom), pastilleDossier(d)),
    h('div', { class: 'fiche-sous fiche-sous-dos' }, h('a', { class: 'obj-lien', href: ancre('template', { id: d.modele_id }) }, ic('modele'), h('span', null, d.modele)),
      h('span', null, libLangueDoc(d.langue)), h('span', null, libPlanif(d.planification)), h('span', null, t('dos.n_versions', { n: nf(versions.length) })))),
  actions.length ? h('div', { class: 'ph-actions' }, actions) : null);
  const bandeaux = [bandeauInchange(d)];
  if (d.erreur) bandeaux.push(h('div', { class: 'note note-danger note-bandeau', role: 'alert' }, ic('alert'), h('span', null, h('b', null, t('dos.erreur_titre')), h('div', { class: 'petit mono coupe' }, d.erreur))));
  if (!d.actif) bandeaux.push(h('div', { class: 'note note-warn note-bandeau' }, ic('alert'), h('span', null, h('b', null, t('dos.inactif_titre')), ' ', t('dos.inactif_texte'))));
  montrer(actif);
  return { node: h('div', { class: 'page page-dossier' }, ph, bandeaux, ob.barre, ...Object.values(ob.panneaux)), titre: d.nom };
}

function panneauVersions(z, d, versions, aller) {
  if (!versions.length) {
    put(z, h('section', { class: 'card' }, h('div', { class: 'card-body' }, videGrand('dossier', t('dos.aucune_version_titre'), t('dos.aucune_version_texte'),
      estOperateur() ? bouton(t('dos.generer'), { ico: 'refresh', cls: 'btn-primary', onclick: ev => genererDossier(ev.currentTarget, d) }) : null))));
    return;
  }
  const lignes = versions.map((v, i) => h('tr', { class: i === 0 ? 'courant' : null },
    h('td', { class: 'nowrap' }, h('b', null, t('dos.v_n', { n: nf(v.numero) })), i === 0 ? h('span', { class: 'pill pill-sm pill-ok pill-derniere' }, t('dos.derniere')) : null),
    h('td', { class: 'nowrap' }, fmtDateHeure(v.date), h('div', { class: 'faible petit' }, relatif(v.date))),
    h('td', null, libDeclVersion(v.declencheur), v.auteur ? h('div', { class: 'faible petit' }, t('dos.par', { a: v.auteur })) : null),
    h('td', { class: 'td-resver' }, resumeVersion(v.resume)),
    h('td', { class: 'td-actions' }, h('span', { class: 'actions-ligne' },
      h('button', { type: 'button', class: 'btn btn-sm btn-ghost btn-ico', title: t('dos.voir_apercu'), 'aria-label': t('dos.voir_apercu_de', { n: nf(v.numero) }), onclick: () => aller('apercu', { v: String(v.numero) }) }, ic('eye')),
      i < versions.length - 1 ? h('button', { type: 'button', class: 'btn btn-sm btn-ghost btn-ico', title: t('dos.comparer_prec'), 'aria-label': t('dos.comparer_de', { a: nf(versions[i + 1].numero), b: nf(v.numero) }), onclick: () => aller('differences', { a: String(versions[i + 1].numero), b: String(v.numero) }) }, ic('comparer')) : h('span', { class: 'btn-ico-vide' }),
      boutonsFichiers(d.id, v.numero)))));
  put(z, h('section', { class: 'card' }, h('div', { class: 'card-body' }, h('p', { class: 'aide aide-zero' }, t('dos.versions_aide', { n: nf(d.conservation) }))),
    h('div', { class: 'card-body flush' }, h('div', { class: 'tbl-wrap' }, h('table', { class: 'tbl tbl-versions' }, h('caption', { class: 'sr-only' }, t('dos.o_versions')),
      h('thead', null, h('tr', null, [t('dos.c_version'), t('col.date'), t('dos.c_declencheur'), t('dos.c_changements_prec')].map(x => h('th', { scope: 'col' }, x)), h('th', { scope: 'col' }, h('span', { class: 'sr-only' }, t('col.actions'))))),
      h('tbody', null, lignes))))));
}

/* ---- aperçu : rendu HTML du contenu structuré d'une version (ou de la génération qu'on obtiendrait maintenant) */
function panneauApercu(z, d, versions, etat, signal) {
  const options = versions.map(v => [String(v.numero), t('ap.version_du', { n: nf(v.numero), d: fmtDateHeure(v.date) })]);
  options.push(['direct', t('ap.direct')]);
  let v = etat.p.v || (versions[0] ? String(versions[0].numero) : 'direct');
  if (!options.some(([k]) => k === v)) v = options[0][0];
  const sel = choix(options, v, { id: 'ap-version' });
  const zFichiers = h('span', { class: 'ap-fichiers' });
  const zone = h('div', { class: 'ap-zone', 'aria-live': 'polite', 'aria-busy': 'false' });
  const barre = h('section', { class: 'card ap-barre' }, h('div', { class: 'card-body' }, h('div', { class: 'filtres' },
    h('label', { class: 'champ-inline', for: 'ap-version' }, ic('eye'), t('ap.afficher')), sel, h('span', { class: 'spacer' }), zFichiers),
  h('p', { class: 'aide ap-legende' }, ic('clock'), ' ', t('ap.legende_mesures'))));
  async function charger() {
    const k = sel.value;
    etat.p.v = versions[0] && k === String(versions[0].numero) ? '' : k;
    remplacerAncre(ancre('document', { id: d.id, onglet: 'apercu', v: etat.p.v }));
    put(zFichiers, k === 'direct' ? h('span', { class: 'faible petit' }, t('ap.direct_note')) : boutonsFichiers(d.id, Number(k)));
    put(zone, chargement());
    zone.setAttribute('aria-busy', 'true');
    try {
      const doc = k === 'direct' ? await api(`/api/v1/documents/${d.id}/preview`, { signal }) : (await api(`/api/v1/documents/${d.id}/versions/${encodeURIComponent(k)}`, { signal })).contenu;
      put(zone, rendreDocument(doc, { direct: k === 'direct' }));
    } catch (e) { if (!estAnnulation(e)) put(zone, blocErreur(e)); }
    finally { zone.setAttribute('aria-busy', 'false'); }
  }
  sel.addEventListener('change', charger);
  put(z, barre, zone);
  charger();
}
function rendreDocument(doc, { direct = false } = {}) {
  const m = doc.meta || {}, g = doc.garde || {}, o = doc.options || {};
  const numero = direct || m.numero === undefined ? t('ap.non_enregistree') : String(m.numero);
  const vars = v => String(v || '').replace(/\{\{\s*date\s*\}\}/g, m.date || '').replace(/\{\{\s*version\s*\}\}/g, numero);
  const chapitres = Array.isArray(doc.chapitres) ? doc.chapitres : [];
  const num = i => (o.numeroter ? `${i + 1}. ` : '');
  const titres = [];
  const garde = h('section', { class: 'doc-garde', 'aria-label': t('ap.garde') },
    g.classification ? h('div', { class: 'doc-classif' }, vars(g.classification)) : null,
    h('h2', { class: 'doc-titre' }, vars(g.titre) || m.dossier || '—'),
    g.sous_titre ? h('p', { class: 'doc-sous-titre' }, vars(g.sous_titre)) : null,
    g.organisation ? h('p', { class: 'doc-org' }, vars(g.organisation)) : null,
    h('dl', { class: 'doc-meta' },
      h('dt', null, t('ap.m_dossier')), h('dd', null, m.dossier || '—'),
      h('dt', null, t('ap.m_version')), h('dd', null, numero),
      h('dt', null, t('ap.m_date')), h('dd', null, m.date || '—'),
      g.auteur ? [h('dt', null, t('ap.m_auteur')), h('dd', null, vars(g.auteur))] : null,
      h('dt', null, t('ap.m_modele')), h('dd', null, m.modele || '—'),
      h('dt', null, t('ap.m_inventaire')), h('dd', null, t('ap.m_inventaire_v', { o: nf(m.objets || 0), c: nf(m.cibles || 0) }))),
    g.mention ? h('p', { class: 'doc-mention' }, vars(g.mention)) : null);
  const corps = chapitres.map((c, i) => {
    const hd = h('h3', { class: 'doc-ch-titre', tabIndex: -1 }, num(i) + (c.titre || ''));
    titres.push([hd, num(i) + (c.titre || '')]);
    return h('section', { class: 'doc-ch' + (c.volatil ? ' doc-volatil' : '') }, hd, (c.blocs || []).map(b => rendreBloc(b, m, numero)));
  });
  const sommaire = o.table_des_matieres && titres.length ? h('nav', { class: 'doc-sommaire', 'aria-label': t('ap.sommaire') }, h('h3', null, t('ap.sommaire')),
    h('ol', null, titres.map(([hd, lib]) => h('li', null, h('button', { type: 'button', class: 'lien-btn', onclick: () => { hd.scrollIntoView({ behavior: 'smooth', block: 'start' }); hd.focus({ preventScroll: true }); } }, lib))))) : null;
  const pied = doc.pied ? h('footer', { class: 'doc-pied' }, vars(doc.pied)) : null;
  return h('article', { class: 'doc', 'aria-label': t('ap.document') }, garde, sommaire, corps, pied);
}
function rendreBloc(b, m, numero) {
  if (!b || typeof b !== 'object') return null;
  switch (b.t) {
    case 'para': return h('p', { class: 'doc-p' }, String(b.texte || ''));
    case 'sous_titre': return h('h4', { class: 'doc-sous' }, String(b.texte || ''));
    case 'liste': return h('ul', { class: 'doc-liste' }, (b.elements || []).map(x => h('li', null, String(x))));
    case 'note': return h('p', { class: 'doc-note' }, ic('info'), h('span', null, String(b.texte || '')));
    case 'tableau': return rendreTableau(b);
    case 'figure': return rendreFigure(b);
    case 'empreinte': return h('dl', { class: 'champs doc-empreinte' }, h('dt', null, t('ap.m_version')), h('dd', null, numero),
      h('dt', null, t('ap.empreinte')), h('dd', null, m.empreinte ? h('code', { class: 'mono coupe sel-tout' }, m.empreinte) : h('span', { class: 'faible' }, t('ap.empreinte_direct'))));
    default: return null;
  }
}
function rendreTableau(b) {
  const cols = Array.isArray(b.colonnes) ? b.colonnes : [];
  const lignes = Array.isArray(b.lignes) ? b.lignes : [];
  if (!lignes.length) return h('p', { class: 'doc-vide' }, String(b.vide || t('ap.vide')));
  const vues = lignes.slice(0, LIGNES_APERCU);
  return h('div', { class: 'doc-tbl-zone' },
    h('div', { class: 'doc-tbl-wrap' }, h('table', { class: 'tbl tbl-compact doc-tbl' },
      h('thead', null, h('tr', null, cols.map(c => h('th', { scope: 'col', class: c.mesure ? 'col-mesure' : null, title: c.mesure ? t('ap.col_mesure') : null }, String(c.titre || ''), c.mesure ? ic('clock') : null)))),
      h('tbody', null, vues.map(x => h('tr', null, (x.cellules || []).map((v, i) => h('td', { class: cols[i] && cols[i].mesure ? 'col-mesure' : null }, String(v === null || v === undefined ? '' : v))))),
        lignes.length > vues.length ? h('tr', null, h('td', { class: 'doc-plus', colspan: String(Math.max(1, cols.length)) }, t('ap.plus_lignes', { n: nf(lignes.length - vues.length) }))) : null))),
    b.note ? h('p', { class: 'doc-note-petite' }, String(b.note)) : null);
}
/* schéma : primitives (rect, texte, ligne) redessinées en SVG par createElementNS, classes préfixées fg- */
function classesFigure(c) { return String(c || '').split(/\s+/).filter(x => /^[a-z0-9-]{1,32}$/.test(x)).map(x => 'fg-' + x).join(' '); }
const nb = v => (Number.isFinite(Number(v)) ? Number(v) : 0);
function dessinerFigure(fig) {
  const W = Math.max(40, Math.min(20000, nb(fig.l) || 400)), H = Math.max(40, Math.min(20000, nb(fig.h) || 120));
  const svg = s('svg', { viewBox: `0 0 ${W} ${H}`, class: 'fig-svg', role: 'img', 'aria-label': String(fig.titre || t('ap.figure')), width: W, height: H, 'font-family': 'inherit' });
  svg.append(s('rect', { class: 'fg-fond', x: 0, y: 0, width: W, height: H }));
  for (const p of (Array.isArray(fig.prims) ? fig.prims : []).slice(0, 50000)) {
    if (!Array.isArray(p)) continue;
    if (p[0] === 'rect') svg.append(s('rect', { class: classesFigure(p[5]), x: nb(p[1]), y: nb(p[2]), width: Math.max(0, nb(p[3])), height: Math.max(0, nb(p[4])), rx: nb(p[6]) }));
    else if (p[0] === 'texte') {
      const e = s('text', { class: classesFigure(p[4]), x: nb(p[1]), y: nb(p[2]), 'text-anchor': ['start', 'middle', 'end'].includes(p[5]) ? p[5] : 'start' }, String(p[3] === null || p[3] === undefined ? '' : p[3]));
      if (/^[1-9]00$/.test(String(p[6] || ''))) e.setAttribute('font-weight', String(p[6]));
      svg.append(e);
    } else if (p[0] === 'ligne') {
      const [x1, y1, x2, y2] = [nb(p[1]), nb(p[2]), nb(p[3]), nb(p[4])], ym = (y1 + y2) / 2;
      svg.append(s('path', { class: classesFigure(p[5]), d: `M${x1} ${y1} C${x1} ${ym} ${x2} ${ym} ${x2} ${y2}`, fill: 'none' }));
    }
  }
  return { svg, W };
}
function rendreFigure(b) {
  const { svg, W } = dessinerFigure(b);
  const zone = h('div', { class: 'doc-fig-zone' }, svg);
  zone.style.setProperty('--fw', `${W}px`);
  const bt = h('button', { type: 'button', class: 'btn btn-sm btn-ghost', 'aria-pressed': 'false' }, ic('taille'), t('ap.taille_reelle'));
  bt.addEventListener('click', () => { const on = !zone.classList.contains('reelle'); zone.classList.toggle('reelle', on); bt.setAttribute('aria-pressed', String(on)); put(bt, ic(on ? 'ajuster' : 'taille'), t(on ? 'ap.ajuster' : 'ap.taille_reelle')); });
  return h('figure', { class: 'doc-fig' }, zone, h('figcaption', null, h('span', null, String(b.titre || '')), bt));
}

/* ---- différences entre deux versions */
function panneauDifferences(z, d, versions, etat, signal) {
  if (versions.length < 2) {
    put(z, h('section', { class: 'card' }, h('div', { class: 'card-body' }, videGrand('comparer', t('dif.deux_titre'), t('dif.deux_texte')))));
    return;
  }
  const nums = versions.map(v => v.numero);
  let b = Number(etat.p.b) || nums[0];
  if (!nums.includes(b)) b = nums[0];
  let a = Number(etat.p.a);
  if (!nums.includes(a) || a === b) a = nums.find(n => n < b) || nums.find(n => n !== b);
  const opt = versions.map(v => [v.numero, t('ap.version_du', { n: nf(v.numero), d: fmtDateHeure(v.date) })]);
  const sA = choix(opt, a, { id: 'dif-a' }), sB = choix(opt, b, { id: 'dif-b' });
  const cMes = caseACocher(t('dif.mesures'), etat.p.mesures === '1');
  const zFichiers = h('span', { class: 'actions-ligne dif-fichiers' });
  const zRes = h('div', { class: 'dif-res', 'aria-live': 'polite' });
  const inverser = h('button', { type: 'button', class: 'btn btn-sm btn-ghost btn-ico', title: t('dif.inverser'), 'aria-label': t('dif.inverser'), onclick: () => { const x = sA.value; sA.value = sB.value; sB.value = x; comparer(); } }, ic('refresh'));
  const barre = h('section', { class: 'card' }, h('div', { class: 'card-body' }, h('div', { class: 'dif-barre' },
    champ(t('dif.version_a'), sA), h('span', { class: 'dif-fleche', 'aria-hidden': 'true' }, ic('fleche')), champ(t('dif.version_b'), sB), inverser,
    h('div', { class: 'champ champ-case dif-mes' }, cMes.el, h('div', { class: 'aide' }, t('dif.mesures_aide'))), h('span', { class: 'spacer' }),
    h('div', { class: 'champ dif-rapport' }, h('span', { class: 'lib-rapport' }, t('dif.rapport')), zFichiers))));
  async function comparer() {
    const va = Number(sA.value), vb = Number(sB.value), mes = cMes.input.checked;
    Object.assign(etat.p, { a: String(va), b: String(vb), mesures: mes ? '1' : '' });
    remplacerAncre(ancre('document', { id: d.id, onglet: 'differences', a: va, b: vb, mesures: etat.p.mesures }));
    if (va === vb) { put(zRes, h('section', { class: 'card' }, h('div', { class: 'card-body' }, vide(t('dif.meme_version'), 'info')))); put(zFichiers); return; }
    const q = new URLSearchParams({ a: va, b: vb, mesures: mes ? 1 : 0 }).toString();
    const bf = (fmt, lib) => h('button', { type: 'button', class: 'btn btn-sm btn-fichier', title: t('dif.rapport_fmt', { f: lib }), 'aria-label': t('dif.rapport_fmt', { f: lib }), onclick: ev => telecharger(ev.currentTarget, `/api/v1/documents/${d.id}/diff/file?${q}&format=${fmt}`, `kompendo-v${va}-v${vb}.${fmt}`) }, ic('download'), lib);
    put(zFichiers, bf('docx', t('dos.word')), bf('pdf', t('dos.pdf')));
    put(zRes, chargement());
    try { put(zRes, rendreDifferences(await api(`/api/v1/documents/${d.id}/diff?${q}`, { signal }))); }
    catch (e) { if (!estAnnulation(e)) put(zRes, blocErreur(e)); }
  }
  [sA, sB, cMes.input].forEach(x => x.addEventListener('change', comparer));
  put(z, barre, zRes);
  comparer();
}
function rendreDifferences(x) {
  const s0 = x.resume || {}, n = k => Number(s0[k]) || 0;
  const intro = h('p', { class: 'aide dif-intro' }, t('dif.intro', { a: nf(x.a), da: x.date_a || '—', b: nf(x.b), db: x.date_b || '—' }), ' ', t(x.mesures ? 'dif.avec_mesures' : 'dif.sans_mesures'));
  if (x.identique) return h('div', { class: 'dif' }, intro, h('section', { class: 'card' }, h('div', { class: 'card-body' }, videGrand('check', t('dif.identique_titre'), t('dif.identique_texte')))));
  const tuile = (cls, ico, lib, v, sous) => h('div', { class: 'kpi kpi-dif ' + cls }, h('div', { class: 'top' }, ic(ico), lib), h('div', { class: 'big' }, nf(v)), sous ? h('div', { class: 'sub' }, sous) : null);
  const blocs = [intro, h('div', { class: 'kpi-row kpi-dif-row' },
    tuile('kpi-ajout', 'plus-cercle', t('dif.k_ajouts'), n('la')),
    tuile('kpi-disp', 'moins-cercle', t('dif.k_retraits'), n('lr')),
    tuile('kpi-modif', 'modif', t('dif.k_modifs'), n('lm')),
    tuile('kpi-ch', 'sommaire', t('dif.k_chapitres'), n('ca') + n('cr') + n('cm'), t('dif.k_chapitres_sub', { a: nf(n('ca')), r: nf(n('cr')), m: nf(n('cm')) })),
    tuile('kpi-ts', 'texte', t('dif.k_textes'), n('t') + n('s'), t('dif.k_textes_sub', { t: nf(n('t')), s: nf(n('s')) })))];
  if ((x.garde || []).length) {
    const lignesG = x.garde.map(gx => h('tr', null,
      h('td', { class: 'td-attr' }, aCle('mod.g_' + gx.champ) ? t('mod.g_' + gx.champ) : String(gx.champ)),
      h('td', { class: 'td-avant' }, h('span', { class: 'val' }, String(gx.avant || '—'))),
      h('td', { class: 'td-fl', 'aria-hidden': 'true' }, ic('fleche')),
      h('td', { class: 'td-apres' }, h('span', { class: 'val' }, String(gx.apres || '—')))));
    const tbl = h('table', { class: 'tbl tbl-diff' }, h('caption', { class: 'sr-only' }, t('dif.garde')),
      h('thead', null, h('tr', null, h('th', { scope: 'col' }, t('dif.champ')), h('th', { scope: 'col' }, t('chg.avant')), h('th', { scope: 'col', class: 'td-fl' }, h('span', { class: 'sr-only' }, t('chg.devient'))), h('th', { scope: 'col' }, t('chg.apres')))),
      h('tbody', null, lignesG));
    blocs.push(carte(t('dif.garde'), 'garde', h('div', { class: 'tbl-wrap' }, tbl), { flush: true, cls: 'dif-ch dif-modifie' }));
  }
  for (const e of x.chapitres || []) blocs.push(carteChapitreDiff(e));
  return h('div', { class: 'dif' }, blocs);
}
function pastilleEtatChapitre(e) {
  if (e.etat === 'ajoute') return h('span', { class: 'pill nat nat-ajout' }, ic('plus-cercle'), t('dif.ch_ajoute'));
  if (e.etat === 'retire') return h('span', { class: 'pill nat nat-disparition' }, ic('moins-cercle'), t('dif.ch_retire'));
  return h('span', { class: 'pill nat nat-modification' }, ic('modif'), t('dif.ch_modifie'));
}
function carteChapitreDiff(e) {
  const corps = [];
  if (e.ancien_titre) corps.push(h('p', { class: 'note' }, ic('edit'), h('span', null, t('dif.renomme', { a: e.ancien_titre, b: e.titre }))));
  if (e.etat !== 'modifie') corps.push(h('p', { class: 'aide' }, t(e.etat === 'ajoute' ? 'dif.ch_ajoute_texte' : 'dif.ch_retire_texte')));
  for (const tb of e.tableaux || []) {
    if (tb.colonnes_changees) corps.push(h('div', { class: 'note note-warn' }, ic('alert'), h('span', null, h('b', null, t('dif.colonnes')))));
    if ((tb.ajouts || []).length) corps.push(h('h3', { class: 'dif-sous dif-sous-aj' }, ic('plus-cercle'), t('dif.lignes_aj', { n: nf(tb.n_ajouts) })), tableLignesDiff(tb.colonnes, tb.ajouts, 'aj', tb.n_ajouts));
    if ((tb.retraits || []).length) corps.push(h('h3', { class: 'dif-sous dif-sous-ret' }, ic('moins-cercle'), t('dif.lignes_ret', { n: nf(tb.n_retraits) })), tableLignesDiff(tb.colonnes, tb.retraits, 'ret', tb.n_retraits));
    if ((tb.modifs || []).length) corps.push(h('h3', { class: 'dif-sous dif-sous-mod' }, ic('modif'), t('dif.lignes_mod', { n: nf(tb.n_modifs) })), tableModifsDiff(tb.modifs, tb.n_modifs));
  }
  if (e.textes) {
    const ret = e.textes.retire || [], aj = e.textes.ajoute || [];
    corps.push(h('h3', { class: 'dif-sous dif-sous-mod' }, ic('texte'), t('dif.texte_modifie')),
      h('ul', { class: 'dif-textes' }, ret.map(l => h('li', { class: 'dif-ret' }, h('span', { class: 'dif-signe', 'aria-hidden': 'true' }, '−'), h('span', { class: 'sr-only' }, t('dif.retire')), h('span', null, l))),
        aj.map(l => h('li', { class: 'dif-aj' }, h('span', { class: 'dif-signe', 'aria-hidden': 'true' }, '+'), h('span', { class: 'sr-only' }, t('dif.ajoute')), h('span', null, l)))));
  }
  for (const sc of e.schemas || []) corps.push(h('p', { class: 'dif-schema' }, ic('schema'), h('span', null, h('b', null, sc.titre || t('ap.figure')), ' — ', t('dif.schema', { a: nf(sc.avant), b: nf(sc.apres) }))));
  if (!corps.length) corps.push(vide(t('dif.ch_rien'), 'info'));
  return h('section', { class: 'card dif-ch dif-' + (['ajoute', 'retire'].includes(e.etat) ? e.etat : 'modifie') },
    h('div', { class: 'card-head' }, ic('sommaire'), h('h2', { class: 'card-title' }, e.titre || e.id), h('div', { class: 'card-actions' }, pastilleEtatChapitre(e))),
    h('div', { class: 'card-body' }, corps));
}
function tableLignesDiff(cols, lignes, sens, total) {
  const vues = lignes.slice(0, LIGNES_DIFF);
  const reste = Math.max(0, (Number(total) || lignes.length) - vues.length);
  const corps = h('tbody');
  for (const x of vues) {
    corps.append(h('tr', { class: 'dif-' + sens },
      h('td', { class: 'dif-signe-col' }, ic(sens === 'aj' ? 'plus-cercle' : 'moins-cercle'), h('span', { class: 'sr-only' }, t(sens === 'aj' ? 'dif.ajoute' : 'dif.retire'))),
      (x.cellules || []).map(v => h('td', null, String(v === null || v === undefined ? '' : v)))));
  }
  if (reste) corps.append(h('tr', null, h('td', { class: 'doc-plus', colspan: String((cols || []).length + 1) }, t('dif.plus', { n: nf(reste) }))));
  const tete = h('thead', null, h('tr', null, h('th', { scope: 'col', class: 'dif-signe-col' }, h('span', { class: 'sr-only' }, t('dif.sens'))), (cols || []).map(c => h('th', { scope: 'col' }, String(c)))));
  return h('div', { class: 'tbl-wrap dif-wrap' }, h('table', { class: 'tbl tbl-compact dif-tbl dif-tbl-' + sens }, tete, corps));
}
function tableModifsDiff(modifs, total) {
  const vues = modifs.slice(0, LIGNES_DIFF);
  const reste = Math.max(0, (Number(total) || modifs.length) - vues.length);
  const corps = h('tbody');
  for (const x of vues) {
    const champs = x.champs || [];
    champs.forEach((c, j) => corps.append(h('tr', { class: j === 0 ? 'dif-premier' : null },
      j === 0 ? h('td', { class: 'td-attr dif-elem', rowspan: String(champs.length) }, String(x.nom || x.cle || '—')) : null,
      h('td', { class: 'dif-col' }, String(c.colonne || '')),
      h('td', { class: 'td-avant' }, h('span', { class: 'val' }, String(c.avant === '' || c.avant === null || c.avant === undefined ? '—' : c.avant))),
      h('td', { class: 'td-fl', 'aria-hidden': 'true' }, ic('fleche')),
      h('td', { class: 'td-apres' }, h('span', { class: 'val' }, String(c.apres === '' || c.apres === null || c.apres === undefined ? '—' : c.apres))))));
  }
  if (reste) corps.append(h('tr', null, h('td', { class: 'doc-plus', colspan: '5' }, t('dif.plus', { n: nf(reste) }))));
  return h('div', { class: 'tbl-wrap dif-wrap' }, h('table', { class: 'tbl tbl-diff dif-modifs' },
    h('thead', null, h('tr', null, h('th', { scope: 'col' }, t('dif.element')), h('th', { scope: 'col' }, t('dif.colonne')), h('th', { scope: 'col' }, t('chg.avant')), h('th', { scope: 'col', class: 'td-fl' }, h('span', { class: 'sr-only' }, t('chg.devient'))), h('th', { scope: 'col' }, t('chg.apres')))),
    corps));
}

/* ---- réglages du dossier, suppression */
async function panneauReglagesDossier(z, d, versions, signal) {
  put(z, chargement());
  let modeles, cibles;
  try { [modeles, cibles] = await Promise.all([api('/api/v1/templates', { signal }), api('/api/v1/targets', { signal })]); }
  catch (e) { if (!estAnnulation(e)) put(z, blocErreur(e)); return; }
  const f = formulaireDossier(d, modeles, cibles);
  const err = erreurForm();
  const bt = h('button', { class: 'btn btn-primary', type: 'submit' }, ic('check'), t('commun.enregistrer'));
  const form = h('form', { class: 'form-pile', novalidate: true }, f.el, err, estOperateur() ? h('div', { class: 'btn-ligne btn-ligne-g' }, bt) : null);
  if (!estOperateur()) f.verrouiller();
  form.addEventListener('submit', async ev => {
    ev.preventDefault();
    const corps = f.lire(err);
    if (!corps) return;
    bt.disabled = true;
    try { const r = await api(`/api/v1/documents/${d.id}`, { method: 'PUT', body: corps }); toast(t('dos.enregistre', { d: r.nom })); rafraichirCompteurs(); router(); }
    catch (e) { if (!estAnnulation(e)) f.erreurServeur(e, err); } finally { bt.disabled = false; }
  });
  const blocs = [h('section', { class: 'card' }, h('div', { class: 'card-head' }, ic('edit'), h('h2', { class: 'card-title' }, t('dos.o_reglages'))),
    h('div', { class: 'card-body' }, estOperateur() ? null : h('div', { class: 'note note-bas' }, ic('lock'), h('span', null, t('dos.lecture_seule'))), form))];
  if (estAdmin()) {
    blocs.push(h('section', { class: 'card carte-danger carte-suite' }, h('div', { class: 'card-head' }, ic('trash'), h('h2', { class: 'card-title' }, t('dos.suppr_carte'))),
      h('div', { class: 'card-body' }, h('p', { class: 'aide-zero' }, h('b', null, t('dos.suppr_avert', { n: nf(versions.length) })), ' ', t('dos.suppr_aide')),
        h('div', { class: 'btn-ligne btn-ligne-g' }, bouton(t('dos.supprimer'), { ico: 'trash', cls: 'btn-danger', onclick: () => supprimerDossier(d, versions.length) })))));
  }
  put(z, blocs);
}
async function supprimerDossier(d, n) {
  if (!await confirmer(t('dos.suppr_titre', { d: d.nom }), t('dos.suppr_texte', { d: d.nom, n: nf(n) }), t('commun.supprimer'))) return;
  try { await api(`/api/v1/documents/${d.id}`, { method: 'DELETE' }); toast(t('dos.supprime', { d: d.nom })); rafraichirCompteurs(); allerA('#/documents'); }
  catch (e) { toast(e.message, true); }
}

/* ================================================================== 11. Modèles de dossier (#/templates, #/template?id= | ?nouveau=1) */
async function catalogue(signal) {
  if (!K.catalogue) K.catalogue = await api('/api/v1/templates/catalog', { signal });
  return K.catalogue;
}
const texteCat = x => x[LANGUE] || x['fr'];
function libTypeChapitre(ty, cat) { const c = cat.chapitres[ty]; return c ? texteCat(c.titre) : String(ty || '—'); }
function nomLibre(base, noms) {
  const b = String(base).slice(0, 110);
  let n = b, i = 2;
  while (noms.includes(n)) n = `${b} ${i++}`;
  return n;
}
async function ecranModeles(params, signal) {
  const [mods, doss] = await Promise.all([api('/api/v1/templates', { signal }), api('/api/v1/documents', { signal }), catalogue(signal)]);
  const usage = {};
  doss.forEach(d => { (usage[d.modele_id] = usage[d.modele_id] || []).push(d); });
  const noms = mods.map(m => m.nom);
  const actions = [];
  if (estOperateur()) {
    actions.push(bouton(t('mod.importer'), { ico: 'upload', cls: 'btn-ghost', onclick: () => dialogueImportModele(noms) }));
    actions.push(h('a', { class: 'btn btn-primary', href: '#/template?nouveau=1' }, ic('plus'), t('mod.nouveau')));
  }
  const lignes = mods.map(m => {
    const u = usage[m.id] || [];
    return ligneCliquable(ancre('template', { id: m.id }), [
      h('td', { class: 'td-nom' }, h('a', { class: 'obj-lien', href: ancre('template', { id: m.id }) }, ic('modele', 'ico-ka'), h('span', null, m.nom))),
      h('td', { class: 'num' }, nf(m.chapitres)),
      h('td', { class: 'td-usage' }, u.length ? h('span', { class: 'puces' }, u.slice(0, 4).map(d => h('a', { class: 'puce', href: ancre('document', { id: d.id }) }, d.nom)), u.length > 4 ? h('span', { class: 'faible petit' }, t('val.et_plus', { n: nf(u.length - 4) })) : null) : h('span', { class: 'faible' }, t('mod.aucun_dossier'))),
      h('td', { class: 'nowrap' }, h('span', { title: fmtDateHeure(m.modifie) }, relatif(m.modifie)), m.auteur ? h('div', { class: 'faible petit' }, t('dos.par', { a: m.auteur })) : null),
      h('td', { class: 'td-actions' }, h('div', { class: 'actions-ligne' },
        h('a', { class: 'btn btn-sm btn-ghost btn-ico', href: ancre('template', { id: m.id }), title: t(estOperateur() ? 'commun.modifier' : 'mod.ouvrir'), 'aria-label': t(estOperateur() ? 'mod.modifier_de' : 'mod.ouvrir_de', { m: m.nom }) }, ic(estOperateur() ? 'edit' : 'eye')),
        estOperateur() ? h('button', { type: 'button', class: 'btn btn-sm btn-ghost btn-ico', title: t('mod.dupliquer'), 'aria-label': t('mod.dupliquer_de', { m: m.nom }), onclick: ev => dupliquerModele(ev.currentTarget, m.id, noms) }, ic('copy')) : null,
        h('button', { type: 'button', class: 'btn btn-sm btn-ghost btn-ico', title: t('mod.exporter'), 'aria-label': t('mod.exporter_de', { m: m.nom }), onclick: ev => telecharger(ev.currentTarget, `/api/v1/templates/${m.id}/export`, 'modele.json') }, ic('download')),
        estAdmin() ? h('button', { type: 'button', class: 'btn btn-sm btn-ghost btn-danger btn-ico', title: t('commun.supprimer'), 'aria-label': t('mod.supprimer_de', { m: m.nom }), onclick: () => supprimerModele(m, u, mods.length) }, ic('trash')) : null))]);
  });
  const table = h('div', { class: 'tbl-wrap' }, h('table', { class: 'tbl tbl-modeles' }, h('caption', { class: 'sr-only' }, t('nav.modeles')),
    h('thead', null, h('tr', null, h('th', { scope: 'col' }, t('mod.c_modele')), h('th', { scope: 'col', class: 'num' }, t('mod.c_chapitres')), h('th', { scope: 'col' }, t('mod.c_usage')), h('th', { scope: 'col' }, t('mod.c_modifie')), h('th', { scope: 'col' }, h('span', { class: 'sr-only' }, t('col.actions'))))),
    h('tbody', null, lignes)));
  return { node: h('div', { class: 'page' }, entete(t('nav.modeles'), t('mod.sous', { n: nf(mods.length) }), actions),
    h('section', { class: 'card' }, h('div', { class: 'card-body' }, h('p', { class: 'aide aide-zero' }, t('mod.liste_aide'))), h('div', { class: 'card-body flush' }, table))) };
}
async function dupliquerModele(btn, id, noms) {
  btn.disabled = true;
  try {
    const m = await api(`/api/v1/templates/${id}`);
    const c = Object.assign({}, m.contenu, { nom: nomLibre(t('mod.copie_de', { m: m.nom }), noms) });
    const r = await api('/api/v1/templates', { method: 'POST', body: c });
    toast(t('mod.duplique', { m: r.nom }));
    allerA(ancre('template', { id: r.id }));
  } catch (e) { toast(e.message, true); } finally { btn.disabled = false; }
}
async function supprimerModele(m, utilise, nbModeles) {
  if (utilise.length || nbModeles <= 1) {
    const dl = fenetre(t('mod.suppr_impossible_titre', { m: m.nom }));
    put(dl.el, h('div', { class: 'form-pile dlg-pad-large' },
      h('div', { class: 'note note-warn' }, ic('alert'), h('span', null, h('b', null, utilise.length ? t('mod.suppr_utilise', { m: m.nom, n: nf(utilise.length) }) : t('mod.suppr_dernier')), ' ', utilise.length ? t('mod.suppr_utilise_aide') : '')),
      utilise.length ? h('ul', { class: 'liste-simple' }, utilise.map(d => h('li', null, h('a', { href: ancre('document', { id: d.id, onglet: 'reglages' }), onclick: () => dl.fermer() }, d.nom)))) : null,
      h('div', { class: 'btn-ligne' }, bouton(t('commun.fermer'), { cls: 'btn-primary', onclick: () => dl.fermer() }))));
    return;
  }
  if (!await confirmer(t('mod.suppr_titre', { m: m.nom }), t('mod.suppr_texte', { m: m.nom }), t('commun.supprimer'))) return;
  try { await api(`/api/v1/templates/${m.id}`, { method: 'DELETE' }); toast(t('mod.supprime', { m: m.nom })); allerA('#/templates'); }
  catch (e) { toast(e.message, true); }
}
function dialogueImportModele(noms) {
  const dl = fenetre(t('mod.import_titre'));
  const err = erreurForm();
  const fichier = h('input', { type: 'file', class: 'input input-fichier', accept: '.json,application/json' });
  const iNom = entree({ maxLength: 120 });
  const zInfo = h('div', { 'aria-live': 'polite' });
  let lu = null;
  fichier.addEventListener('change', async () => {
    lu = null; put(zInfo); err.textContent = '';
    const f = fichier.files[0];
    if (!f) return;
    if (f.size > 2 * 1024 * 1024) { err.textContent = t('mod.import_err_taille'); return; }
    try {
      const x = JSON.parse(await f.text());
      if (!x || typeof x !== 'object' || Array.isArray(x) || (x.format !== undefined && x.format !== 'kompendo-modele') || !Array.isArray(x.chapitres)) throw new Error('format');
      lu = x;
    } catch (e) { err.textContent = t('mod.import_err_format'); return; }
    iNom.value = nomLibre(String(lu.nom || t('mod.nouveau_nom')).slice(0, 120), noms);
    put(zInfo, h('div', { class: 'resultat ok' }, ic('check'), h('span', null, h('b', null, t('mod.import_lu', { n: nf(lu.chapitres.length) })), ' ', String(lu.nom || ''))));
  });
  const bt = h('button', { class: 'btn btn-primary', type: 'submit' }, ic('upload'), t('mod.importer'));
  const form = h('form', { class: 'form-pile dlg-pad-large', novalidate: true },
    h('p', { class: 'wiz-lead' }, t('mod.import_lead')),
    champ(t('mod.import_fichier'), fichier, t('mod.import_fichier_aide')), zInfo,
    champ(t('mod.nom'), iNom, t('mod.import_nom_aide')),
    h('div', { class: 'note' }, ic('lock'), h('span', null, t('mod.import_note'))),
    err, h('div', { class: 'btn-ligne' }, bouton(t('commun.annuler'), { cls: 'btn-ghost', onclick: () => dl.fermer() }), bt));
  form.addEventListener('submit', async ev => {
    ev.preventDefault();
    err.textContent = '';
    if (!lu) { err.textContent = t('mod.import_err_fichier'); return; }
    const nom = iNom.value.trim();
    if (!nom) { err.textContent = t('mod.err_nom'); iNom.focus(); return; }
    bt.disabled = true;
    try {
      const r = await api('/api/v1/templates/import', { method: 'POST', body: Object.assign({}, lu, { nom }) });
      dl.fermer(); toast(t('mod.importe', { m: r.nom })); allerA(ancre('template', { id: r.id }));
    } catch (e) { if (!estAnnulation(e)) { err.textContent = e.message; if (e.cle === 'dossier.doublon') iNom.focus(); } } finally { bt.disabled = false; }
  });
  put(dl.el, form);
  setTimeout(() => fichier.focus(), 40);
}

/* ---- éditeur de modèle : nom, page de garde et options, chapitres (liste réordonnable + détail du chapitre) */
const BI = v => (v && typeof v === 'object' ? { fr: String(v.fr || ''), en: String(v.en || '') } : { fr: String(v || ''), en: String(v || '') });
/* {fr, en} → texte du modèle : absent si vide, simple si identique ou d'une seule langue, {fr, en} sinon */
function horsBi(v) {
  const fr = v.fr.trim() ? v.fr : '', en = v.en.trim() ? v.en : '';
  if (!fr && !en) return undefined;
  if (!fr || !en || fr === en) return fr || en;
  return { fr, en };
}
function chEnEdition(c) {
  return { id: c.id, type: c.type, titre: BI(c.titre), intro: BI(c.intro), texte: BI(c.texte), colonnes: Array.isArray(c.colonnes) ? [...c.colonnes] : null,
    plateformes: Array.isArray(c.plateformes) ? [...c.plateformes] : [], vue: c.vue || null, jours: c.jours, limite: c.limite, mesures: c.mesures };
}
function chSortie(c, cat) {
  const r = { id: c.id, type: c.type };
  const ti = horsBi(c.titre);
  if (ti !== undefined) r.titre = ti;
  if (c.type === 'texte') { const tx = horsBi(c.texte); r.texte = tx === undefined ? '' : tx; }
  else { const it = horsBi(c.intro); if (it !== undefined) r.intro = it; }
  const cols = ((cat.chapitres[c.type] || {}).colonnes || []).map(x => x.cle);
  if (cols.length && c.colonnes && c.colonnes.length !== cols.length) r.colonnes = cols.filter(k => c.colonnes.includes(k));
  if (PLAT_CHAPITRES.includes(c.type) && c.plateformes.length) r.plateformes = [...c.plateformes];
  if (c.type === 'schema') r.vue = c.vue || cat.vues[0];
  if (c.type === 'changements' && c.jours) r.jours = c.jours;
  if (cols.length && c.limite) r.limite = c.limite;
  if (cols.length && c.mesures === false) r.mesures = false;
  return r;
}
/* champ bilingue : français et anglais côte à côte */
function champBi(lib, val, { multi = false, rows = 3, max = 200, ph = null, aide = null, surChange = null, lecture = false } = {}) {
  const uid = 'bi-' + Math.random().toString(36).slice(2, 8);
  const mk = lg => {
    const e = multi ? h('textarea', { class: 'input', rows, maxLength: max, id: `${uid}-${lg}`, disabled: lecture }) : entree({ maxLength: max, id: `${uid}-${lg}`, disabled: lecture });
    e.lang = lg;
    e.value = val[lg] || '';
    e.dataset.vars = '1';
    if (ph && ph[lg]) e.placeholder = ph[lg];
    e.setAttribute('aria-label', t('bi.aria', { c: lib, l: t('bi.' + lg) }));
    e.addEventListener('input', () => { val[lg] = e.value; if (surChange) surChange(); });
    return e;
  };
  const fr = mk('fr'), en = mk('en');
  if (aide) { fr.setAttribute('aria-describedby', uid + '-aide'); en.setAttribute('aria-describedby', uid + '-aide'); }
  const el = h('div', { class: 'champ champ-bi', role: 'group', 'aria-labelledby': uid + '-lib' },
    h('div', { class: 'bi-lib', id: uid + '-lib' }, lib),
    h('div', { class: 'bi-grille' }, h('div', { class: 'bi-l' }, h('label', { class: 'bi-lang', for: fr.id }, t('bi.fr')), fr), h('div', { class: 'bi-l' }, h('label', { class: 'bi-lang', for: en.id }, t('bi.en')), en)),
    aide ? h('div', { class: 'aide', id: uid + '-aide' }, aide) : null);
  return { el, fr, en };
}
function insererVariable(champCible, v) {
  if (!champCible || champCible.disabled || !document.body.contains(champCible)) return false;
  const txt = `{{${v}}}`;
  const a = champCible.selectionStart ?? champCible.value.length, b = champCible.selectionEnd ?? a;
  champCible.setRangeText(txt, a, b, 'end');
  champCible.dispatchEvent(new Event('input', { bubbles: true }));
  champCible.focus();
  return true;
}
function pucesVariables(cat, cible, lecture) {
  return h('div', { class: 'vars', role: 'group', 'aria-label': t('mod.variables') }, cat.variables.map(v => h('button', { type: 'button', class: 'var-puce mono', disabled: lecture, title: aCle('var.' + v) ? t('var.' + v) : v,
    'aria-label': t('mod.inserer_var', { v, d: aCle('var.' + v) ? t('var.' + v) : v }), onmousedown: ev => ev.preventDefault(), onclick: () => { if (!insererVariable(cible(), v)) toast(t('mod.var_choisir_champ')); } }, `{{${v}}}`)));
}
function dialogueAjoutChapitre(cat, surChoix) {
  const dl = fenetre(t('mod.ajout_titre'), { large: true });
  const cartes = Object.keys(cat.chapitres).map(ty => {
    const c = cat.chapitres[ty];
    return h('button', { type: 'button', class: 'svc svc-ch', onclick: () => { dl.fermer(); surChoix(ty); } }, ic(ICONE_CHAPITRE[ty] || 'file'),
      h('span', { class: 'svc-txt' }, h('b', null, texteCat(c.titre)), h('span', null, aCle('mod.ty_' + ty + '_d') ? t('mod.ty_' + ty + '_d') : '')),
      c.colonnes.length ? h('span', { class: 'pill pill-sm svc-api' }, ic('tableau'), t('mod.n_colonnes', { n: nf(c.colonnes.length) })) : h('span'), h('span'));
  });
  put(dl.el, h('div', { class: 'form-pile' }, h('p', { class: 'wiz-lead' }, t('mod.ajout_lead')), h('div', { class: 'services' }, cartes)));
  setTimeout(() => { const b = $('.svc', dl.el); if (b) b.focus(); }, 30);
}
async function ecranModele(params, signal) {
  const cat = await catalogue(signal);
  const mid = Number(params.get('id')) || null;
  let src, meta = null;
  if (mid) { meta = await api(`/api/v1/templates/${mid}`, { signal }); src = meta.contenu || {}; }
  else {
    src = JSON.parse(JSON.stringify(cat.defaut));
    src.nom = nomLibre(t('mod.nouveau_nom'), (await api('/api/v1/templates', { signal })).map(m => m.nom));
  }
  const lecture = !estOperateur();
  const po = src.options || {};
  const E = { nom: src.nom || '', garde: {}, toc: po.table_des_matieres !== false, num: po.numeroter !== false, pied: BI(po.pied_de_page),
    chapitres: (src.chapitres || []).map(chEnEdition), sel: 0, sale: !mid, errCh: null, dernier: null };
  CHAMPS_GARDE.forEach(k => { E.garde[k] = BI((src.page_de_garde || {})[k]); });
  const annonce = h('div', { class: 'sr-only', 'aria-live': 'polite' });
  const pillSale = h('span', { class: 'pill pill-warn', hidden: !E.sale }, ic('edit'), t('mod.non_enregistre'));
  const marquer = () => { E.sale = true; pillSale.hidden = false; };
  const titreH1 = h('h1', null, E.nom || t('mod.sans_nom'));
  const iNom = entree({ maxLength: 120, value: E.nom, disabled: lecture });
  const errNom = h('div', { class: 'form-erreur', role: 'alert' });
  iNom.addEventListener('input', () => { E.nom = iNom.value; titreH1.textContent = E.nom || t('mod.sans_nom'); iNom.removeAttribute('aria-invalid'); errNom.textContent = ''; marquer(); });
  const btSave = bouton(t('commun.enregistrer'), { ico: 'check', cls: 'btn-primary', onclick: () => enregistrer() });
  const actions = [];
  if (mid) {
    actions.push(bouton(t('mod.exporter'), { ico: 'download', cls: 'btn-ghost', onclick: ev => { if (E.sale) toast(t('mod.exporter_enregistre')); telecharger(ev.currentTarget, `/api/v1/templates/${mid}/export`, 'modele.json'); } }));
    if (!lecture) actions.push(bouton(t('mod.dupliquer'), { ico: 'copy', cls: 'btn-ghost', onclick: async ev => dupliquerModele(ev.currentTarget, mid, (await api('/api/v1/templates')).map(m => m.nom)) }));
    if (estAdmin()) actions.push(bouton(t('commun.supprimer'), { ico: 'trash', cls: 'btn-ghost btn-danger', onclick: async () => {
      try { const [doss, mods] = await Promise.all([api('/api/v1/documents'), api('/api/v1/templates')]); supprimerModele({ id: mid, nom: meta.nom }, doss.filter(d => d.modele_id === mid), mods.length); } catch (e) { toast(e.message, true); }
    } }));
  }
  if (!lecture) actions.push(btSave);
  const retour = h('a', { class: 'retour', href: '#/templates' }, ic('chev-l'), t('mod.retour'));
  retour.addEventListener('click', async ev => {
    if (!E.sale || lecture) return;
    ev.preventDefault();
    if (await confirmer(t('mod.quitter_titre'), t('mod.quitter_texte', { m: E.nom || t('mod.sans_nom') }), t('mod.quitter'))) { E.sale = false; location.hash = '#/templates'; }
  });
  const ph = h('div', { class: 'ph' }, h('div', { class: 'ph-txt' }, retour,
    h('div', { class: 'fiche-titre' }, h('span', { class: 'fiche-ico' }, ic('modele')), titreH1, pillSale),
    h('div', { class: 'fiche-sous' }, mid ? t('mod.sous_modele', { d: relatif(meta.modifie), a: meta.auteur || '—' }) : t('mod.sous_nouveau'))),
  actions.length ? h('div', { class: 'ph-actions' }, actions) : null);
  const carteNom = h('section', { class: 'card mod-nom' }, h('div', { class: 'card-body' }, h('div', { class: 'form-2' }, champ(t('mod.nom'), iNom, t('mod.nom_aide')),
    lecture ? h('div', { class: 'note' }, ic('lock'), h('span', null, t('mod.lecture_seule'))) : h('div', { class: 'note' }, ic('info'), h('span', null, t('mod.effet')))), errNom));
  const ob = onglets('mod', [['chapitres', t('mod.o_chapitres'), 'sommaire', E.chapitres.length], ['garde', t('mod.o_garde'), 'garde']], ['garde', 'chapitres'].includes(params.get('onglet')) ? params.get('onglet') : 'chapitres',
    o => remplacerAncre(ancre('template', Object.assign(mid ? { id: mid } : { nouveau: 1 }, { onglet: o === 'chapitres' ? '' : o }))));
  const editeur = h('div', { class: 'mod-editeur' });
  editeur.addEventListener('focusin', ev => { if (ev.target.dataset && ev.target.dataset.vars) E.dernier = ev.target; });
  const champCible = () => E.dernier;

  // -------- chapitres
  const aideClavierId = 'mod-aide-clavier';
  const liste = h('ol', { class: 'mod-liste', 'aria-label': t('mod.liste_aria') });
  const detail = h('section', { class: 'card mod-col-detail' });
  const titreCh = c => c.titre[LANGUE].trim() || c.titre[LANGUE === 'fr' ? 'en' : 'fr'].trim() || libTypeChapitre(c.type, cat);
  const compteOnglet = () => { const n = $('#mod-t-chapitres .onglet-n', ob.barre); if (n) n.textContent = nf(E.chapitres.length); };
  function dessinerListe(focus = null) {
    put(liste, E.chapitres.map((c, i) => {
      const sel = i === E.sel;
      const bSel = h('button', { type: 'button', class: 'mod-ch-btn', 'aria-current': sel ? 'true' : null, 'aria-describedby': aideClavierId, dataset: { i: String(i) } },
        h('span', { class: 'mod-ch-n' }, nf(i + 1)), ic(ICONE_CHAPITRE[c.type] || 'file'), h('span', { class: 'mod-ch-txt' }, h('span', { class: 'mod-ch-titre' }, titreCh(c)), h('span', { class: 'mod-ch-type' }, libTypeChapitre(c.type, cat))));
      bSel.addEventListener('click', () => choisir(i));
      bSel.addEventListener('keydown', ev => {
        if (ev.altKey && (ev.key === 'ArrowUp' || ev.key === 'ArrowDown')) { ev.preventDefault(); if (!lecture) deplacer(i, ev.key === 'ArrowUp' ? -1 : 1); }
        else if (ev.key === 'ArrowUp' || ev.key === 'ArrowDown' || ev.key === 'Home' || ev.key === 'End') {
          ev.preventDefault();
          const j = ev.key === 'Home' ? 0 : ev.key === 'End' ? E.chapitres.length - 1 : i + (ev.key === 'ArrowUp' ? -1 : 1);
          const b = $(`.mod-ch-btn[data-i="${j}"]`, liste);
          if (b) b.focus();
        } else if (ev.key === 'Delete' && !lecture) { ev.preventDefault(); retirer(i); }
      });
      return h('li', { class: 'mod-ch' + (sel ? ' sel' : ''), draggable: !lecture, dataset: { i: String(i) } },
        h('span', { class: 'mod-poignee', 'aria-hidden': 'true' }, ic('poignee')), bSel,
        lecture ? null : h('span', { class: 'mod-ch-act' },
          h('button', { type: 'button', class: 'btn btn-sm btn-ghost btn-ico', title: t('mod.monter'), 'aria-label': t('mod.monter_de', { c: titreCh(c) }), disabled: i === 0, onclick: () => deplacer(i, -1) }, ic('haut')),
          h('button', { type: 'button', class: 'btn btn-sm btn-ghost btn-ico', title: t('mod.descendre'), 'aria-label': t('mod.descendre_de', { c: titreCh(c) }), disabled: i === E.chapitres.length - 1, onclick: () => deplacer(i, 1) }, ic('bas'))));
    }));
    compteOnglet();
    if (focus !== null) { const b = $(`.mod-ch-btn[data-i="${focus}"]`, liste); if (b) b.focus(); }
  }
  function choisir(i, focus = true) { E.sel = i; if (E.errCh && E.errCh.i !== i) E.errCh = null; dessinerListe(focus ? i : null); dessinerDetail(); }
  function deplacerVers(de, vers) {
    if (vers < 0 || vers >= E.chapitres.length || vers === de) return;
    const [c] = E.chapitres.splice(de, 1);
    E.chapitres.splice(vers, 0, c);
    E.sel = vers; E.errCh = null;
    marquer(); dessinerListe(vers); dessinerDetail();
    annonce.textContent = t('mod.deplace', { c: titreCh(c), n: nf(vers + 1), t: nf(E.chapitres.length) });
  }
  const deplacer = (i, sens) => deplacerVers(i, i + sens);
  async function retirer(i) {
    const c = E.chapitres[i];
    if (E.chapitres.length <= 1) { toast(t('mod.dernier_chapitre'), true); return; }
    if (!await confirmer(t('mod.retirer_titre', { c: titreCh(c) }), t('mod.retirer_texte', { c: titreCh(c) }), t('mod.retirer'))) return;
    E.chapitres.splice(i, 1);
    E.sel = Math.min(i, E.chapitres.length - 1); E.errCh = null;
    marquer(); dessinerListe(E.sel); dessinerDetail();
    annonce.textContent = t('mod.retire', { c: titreCh(c) });
  }
  function ajouterChapitre(ty) {
    const base = ty.replace(/_/g, '-');
    const pris = new Set(E.chapitres.map(c => c.id));
    let id = base, k = 2;
    while (pris.has(id)) id = `${base}-${k++}`;
    const c = chEnEdition({ id, type: ty, vue: ty === 'schema' ? cat.vues[0] : undefined, jours: ty === 'changements' ? 30 : undefined });
    const at = Math.min(E.sel + 1, E.chapitres.length);
    E.chapitres.splice(at, 0, c);
    E.sel = at;
    marquer(); dessinerListe(); dessinerDetail();
    annonce.textContent = t('mod.ajoute', { c: titreCh(c), n: nf(at + 1) });
    setTimeout(() => { const i = $('input, textarea', detail); if (i) i.focus(); }, 30);
  }
  let glisse = null;
  const nettoyerGlisse = () => $$('.mod-ch', liste).forEach(x => x.classList.remove('glisse', 'cible-av', 'cible-ap'));
  liste.addEventListener('dragstart', ev => { const li = ev.target.closest && ev.target.closest('.mod-ch'); if (!li || lecture) return; glisse = Number(li.dataset.i); ev.dataTransfer.effectAllowed = 'move'; ev.dataTransfer.setData('text/plain', String(glisse)); li.classList.add('glisse'); });
  liste.addEventListener('dragover', ev => {
    if (glisse === null) return;
    const li = ev.target.closest('.mod-ch');
    if (!li) return;
    ev.preventDefault();
    $$('.mod-ch', liste).forEach(x => x.classList.remove('cible-av', 'cible-ap'));
    const r = li.getBoundingClientRect();
    li.classList.add(ev.clientY < r.top + r.height / 2 ? 'cible-av' : 'cible-ap');
  });
  liste.addEventListener('drop', ev => {
    ev.preventDefault();
    const li = ev.target.closest('.mod-ch');
    const de = glisse;
    glisse = null; nettoyerGlisse();
    if (de === null || !li) return;
    const r = li.getBoundingClientRect();
    let j = Number(li.dataset.i) + (ev.clientY >= r.top + r.height / 2 ? 1 : 0);
    if (j > de) j--;
    deplacerVers(de, j);
  });
  liste.addEventListener('dragend', () => { glisse = null; nettoyerGlisse(); });

  function fieldsetColonnes(c, def) {
    const toutes = def.colonnes.map(x => x.cle);
    const coch = new Set(c.colonnes || toutes);
    const err = h('div', { class: 'form-erreur', role: 'alert' });
    const cases = def.colonnes.map(col => {
      const cb = caseACocher('', coch.has(col.cle), { disabled: lecture });
      put(cb.el.lastChild, col[LANGUE] || col.fr, col.mesure ? h('span', { class: 'pill pill-sm pill-mesure', title: t('mod.mesure_aide') }, ic('clock'), t('mod.mesure')) : null);
      cb.input.dataset.cle = col.cle;
      return cb;
    });
    const maj = ev => {
      err.textContent = '';
      const sel = cases.filter(x => x.input.checked).map(x => x.input.dataset.cle);
      if (!sel.length) { if (ev && ev.target) ev.target.checked = true; err.textContent = t('mod.err_colonnes'); return; }
      c.colonnes = sel.length === toutes.length ? null : sel;
      marquer();
    };
    cases.forEach(x => x.input.addEventListener('change', maj));
    const aMesures = def.colonnes.some(x => x.mesure);
    const cMes = caseACocher(t('mod.c_mesures'), c.mesures !== false, { disabled: lecture || !aMesures });
    cMes.input.addEventListener('change', () => { c.mesures = cMes.input.checked ? undefined : false; marquer(); });
    const tout = bouton(t('mod.toutes_colonnes'), { cls: 'btn-sm btn-ghost', disabled: lecture, onclick: () => { cases.forEach(x => { x.input.checked = true; }); maj(); } });
    return h('fieldset', { class: 'groupe' }, h('legend', null, t('mod.c_colonnes')),
      h('p', { class: 'aide aide-zero' }, t('mod.c_colonnes_aide')), h('div', { class: 'cases-colonnes' }, cases.map(x => x.el)), err,
      h('div', { class: 'btn-ligne btn-ligne-g' }, tout, aMesures ? h('span', { class: 'champ-mes' }, cMes.el) : null),
      aMesures ? h('p', { class: 'aide aide-zero' }, t('mod.c_mesures_aide')) : null);
  }
  function fieldsetPlateformes(c) {
    const cases = cat.plateformes.map(p => {
      const cb = caseACocher('', c.plateformes.includes(p), { disabled: lecture });
      put(cb.el.lastChild, icPlateforme(p), ' ', libPlateforme(p));
      cb.input.addEventListener('change', () => { c.plateformes = cases.filter(x => x.input.checked).map(x => x.p); marquer(); });
      return Object.assign(cb, { p });
    });
    return h('fieldset', { class: 'groupe' }, h('legend', null, t('mod.c_plateformes')), h('p', { class: 'aide aide-zero' }, t('mod.c_plateformes_aide')), h('div', { class: 'cases-colonnes' }, cases.map(x => x.el)));
  }
  function nombre(lib, aide, val, mini, maxi, surVal) {
    const i = entree({ type: 'number', min: mini, max: maxi, value: val === undefined || val === null ? '' : val, class: 'input input-court', disabled: lecture });
    const err = h('div', { class: 'form-erreur', role: 'alert' });
    i.addEventListener('input', () => {
      err.textContent = ''; i.removeAttribute('aria-invalid');
      const v = i.value === '' ? undefined : Number(i.value);
      if (v !== undefined && (!Number.isInteger(v) || v < mini || v > maxi)) { err.textContent = t('mod.err_borne', { a: nf(mini), b: nf(maxi) }); i.setAttribute('aria-invalid', 'true'); return; }
      surVal(v); marquer();
    });
    const z = champ(lib, i, aide);
    z.append(err);
    return z;
  }
  function dessinerDetail() {
    const c = E.chapitres[E.sel];
    if (!c) { put(detail, h('div', { class: 'card-body' }, vide(t('mod.aucun_chapitre')))); return; }
    const def = cat.chapitres[c.type] || { titre: { fr: c.type, en: c.type }, colonnes: [] };
    const sur = () => { marquer(); const x = $(`.mod-ch-btn[data-i="${E.sel}"] .mod-ch-titre`, liste); if (x) x.textContent = titreCh(c); };
    const blocs = [];
    if (E.errCh && E.errCh.i === E.sel) blocs.push(h('div', { class: 'note note-danger', role: 'alert' }, ic('alert'), h('span', null, h('b', null, t('mod.err_serveur')), ' ', E.errCh.msg)));
    blocs.push(champBi(t('mod.c_titre'), c.titre, { ph: def.titre, aide: t('mod.c_titre_aide'), surChange: sur, lecture }).el);
    if (c.type === 'texte') {
      blocs.push(champBi(t('mod.c_texte'), c.texte, { multi: true, rows: 9, max: 20000, surChange: marquer, lecture }).el,
        h('div', { class: 'aide-texte' }, h('b', null, t('mod.mise_en_forme')),
          h('ul', { class: 'mef' }, h('li', null, h('code', null, '## '), t('mod.mef_sous_titre')), h('li', null, h('code', null, '- '), t('mod.mef_puce')), h('li', null, t('mod.mef_paragraphe'))),
          h('b', null, t('mod.variables_cliquer')), pucesVariables(cat, champCible, lecture)));
    } else {
      blocs.push(h('p', { class: 'note' }, ic(ICONE_CHAPITRE[c.type] || 'info'), h('span', null, aCle('mod.ty_' + c.type + '_d') ? t('mod.ty_' + c.type + '_d') : libTypeChapitre(c.type, cat))));
      blocs.push(champBi(t('mod.c_intro'), c.intro, { multi: true, rows: 3, max: 20000, aide: t('mod.c_intro_aide'), surChange: marquer, lecture }).el);
    }
    if (c.type === 'schema') {
      const sV = choix(cat.vues.map(v => [v, t('sch.v_' + v)]), c.vue || cat.vues[0], { disabled: lecture });
      sV.addEventListener('change', () => { c.vue = sV.value; marquer(); });
      blocs.push(champ(t('mod.c_vue'), sV, t('mod.c_vue_aide')));
    }
    if (c.type === 'changements') blocs.push(nombre(t('mod.c_jours'), t('mod.c_jours_aide'), c.jours === undefined ? 30 : c.jours, 1, 366, v => { c.jours = v; }));
    if (def.colonnes.length) blocs.push(fieldsetColonnes(c, def));
    if (PLAT_CHAPITRES.includes(c.type)) blocs.push(fieldsetPlateformes(c));
    if (def.colonnes.length) blocs.push(nombre(t('mod.c_limite'), t('mod.c_limite_aide'), c.limite, 1, 20000, v => { c.limite = v; }));
    put(detail, h('div', { class: 'card-head' }, ic(ICONE_CHAPITRE[c.type] || 'file'), h('h2', { class: 'card-title' }, t('mod.chapitre_n', { n: nf(E.sel + 1), t: libTypeChapitre(c.type, cat) })),
      h('div', { class: 'card-actions' }, h('span', { class: 'faible petit mono', title: t('mod.id_aide') }, c.id),
        lecture ? null : bouton(t('mod.retirer'), { ico: 'trash', cls: 'btn-sm btn-ghost btn-danger', disabled: E.chapitres.length <= 1, onclick: () => retirer(E.sel) }))),
    h('div', { class: 'card-body form-pile' }, blocs));
  }
  const btAjout = bouton(t('mod.ajouter_chapitre'), { ico: 'plus', cls: 'btn-sm btn-ajout-ch', disabled: lecture, onclick: () => dialogueAjoutChapitre(cat, ajouterChapitre) });
  ajouter(ob.panneaux.chapitres, h('div', { class: 'mod-grille' },
    h('section', { class: 'card mod-col-liste' }, h('div', { class: 'card-head' }, ic('sommaire'), h('h2', { class: 'card-title' }, t('mod.o_chapitres'))),
      h('div', { class: 'card-body' }, h('p', { class: 'aide aide-zero', id: aideClavierId }, t(lecture ? 'mod.liste_aide_lecture' : 'mod.liste_aide_clavier')), liste, lecture ? null : btAjout)),
    detail));

  // -------- page de garde et options
  const errGarde = h('div', { class: 'form-erreur', role: 'alert' });
  const cToc = caseACocher(t('mod.toc'), E.toc, { disabled: lecture });
  const cNum = caseACocher(t('mod.numeroter'), E.num, { disabled: lecture });
  cToc.input.addEventListener('change', () => { E.toc = cToc.input.checked; marquer(); });
  cNum.input.addEventListener('change', () => { E.num = cNum.input.checked; marquer(); });
  ajouter(ob.panneaux.garde, h('div', { class: 'grille grille-garde' },
    carte(t('mod.g_carte'), 'garde', h('div', { class: 'form-pile' }, h('p', { class: 'aide aide-zero' }, t('mod.g_aide')),
      CHAMPS_GARDE.map(k => champBi(t('mod.g_' + k), E.garde[k], { multi: k === 'mention', rows: 3, max: k === 'mention' ? 2000 : 200, aide: aCle('mod.g_' + k + '_aide') ? t('mod.g_' + k + '_aide') : null, surChange: marquer, lecture }).el), errGarde)),
    h('div', { class: 'pile' },
      carte(t('mod.options'), 'layers', h('div', { class: 'form-pile' }, cToc.el, cNum.el, champBi(t('mod.pied'), E.pied, { aide: t('mod.pied_aide'), surChange: marquer, lecture }).el)),
      carte(t('mod.variables'), 'variable', h('div', { class: 'form-pile' }, h('p', { class: 'aide aide-zero' }, t('mod.variables_aide')), pucesVariables(cat, champCible, lecture),
        h('dl', { class: 'champs champs-vars' }, cat.variables.map(v => [h('dt', null, h('code', null, `{{${v}}}`)), h('dd', null, aCle('var.' + v) ? t('var.' + v) : v)])))))));

  async function enregistrer() {
    errNom.textContent = ''; errGarde.textContent = ''; E.errCh = null;
    const nom = iNom.value.trim();
    if (!nom) { errNom.textContent = t('mod.err_nom'); iNom.setAttribute('aria-invalid', 'true'); iNom.focus(); return; }
    const corps = { format: 'kompendo-modele', version: 1, nom, page_de_garde: {}, options: { table_des_matieres: E.toc, numeroter: E.num }, chapitres: E.chapitres.map(c => chSortie(c, cat)) };
    CHAMPS_GARDE.forEach(k => { const v = horsBi(E.garde[k]); if (v !== undefined) corps.page_de_garde[k] = v; });
    const pied = horsBi(E.pied);
    if (pied !== undefined) corps.options.pied_de_page = pied;
    btSave.disabled = true;
    try {
      const r = await api(mid ? `/api/v1/templates/${mid}` : '/api/v1/templates', { method: mid ? 'PUT' : 'POST', body: corps });
      E.sale = false; pillSale.hidden = true;
      toast(t('mod.enregistre', { m: r.nom }));
      if (!mid) allerA(ancre('template', { id: r.id }));
    } catch (e) { if (!estAnnulation(e)) placerErreur(e); } finally { btSave.disabled = false; }
  }
  /* erreur de validation du serveur rapprochée de son champ : chapitre, page de garde, nom */
  function placerErreur(e) {
    const msg = e.message || String(e);
    const m = /chapitre ([a-z0-9][a-z0-9_-]*)/.exec(msg);
    const i = m ? E.chapitres.findIndex(c => c.id === m[1]) : -1;
    if (i >= 0) { ob.choisir('chapitres', false); E.errCh = { i, msg }; choisir(i, false); detail.scrollIntoView({ block: 'start', behavior: 'smooth' }); return; }
    if (/page de garde|pied de page|options/.test(msg)) { ob.choisir('garde', false); errGarde.textContent = msg; errGarde.scrollIntoView({ block: 'center' }); return; }
    errNom.textContent = msg;
    if (e.cle === 'dossier.doublon' || /nom du modèle/.test(msg)) { iNom.setAttribute('aria-invalid', 'true'); iNom.focus(); }
    else toast(msg, true);
  }
  dessinerListe();
  dessinerDetail();
  ajouter(editeur, carteNom, ob.barre, ...Object.values(ob.panneaux));
  return { node: h('div', { class: 'page page-modele' }, ph, editeur, annonce), titre: E.nom || t('mod.titre') };
}

/* ================================================================== 12. Ports (#/ports, composant commun ports-view.js) */
async function ecranPorts() {
  if (!window.PORTS_DATA || !window.PortsView) throw new Error(t('ports.absent'));
  const zone = h('div', { class: 'card ports-vue' });
  const page = h('div', { class: 'page ports-page' }, entete(t('adm.ports')), zone);
  const theme = () => (document.documentElement.getAttribute('data-theme') === 'clair' ? 'light' : 'dark');
  let courant = theme();
  const rendre = () => window.PortsView.render(zone, window.PORTS_DATA, LANGUE === 'en' ? 'en' : 'fr', courant);
  const obs = new MutationObserver(() => { if (theme() !== courant) { courant = theme(); rendre(); } });
  obs.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
  return { node: page, monte: rendre, detruire: () => obs.disconnect() };
}

/* ================================================================== démarrage */
function traduirePage() {
  $$('[data-i18n]').forEach(el => { el.textContent = t(el.dataset.i18n); });
  $$('[data-i18n-attr]').forEach(el => el.dataset.i18nAttr.split(/\s+/).forEach(p => { const [a, k] = p.split(':'); if (a && k) el.setAttribute(a, t(k)); }));
}
function majUtilisateur(moi) {
  K.moi = moi;
  MOI = moi;
  const nom = (moi && moi.utilisateur) || '?';
  $('#tb-nom').textContent = nom;
  $('#tb-role').textContent = moi ? libRole(moi.role) : '';
  $('#tb-avatar').textContent = nom.replace(/^.*\\/, '').replace(/@.*/, '').slice(0, 1).toUpperCase() || '?';
  $('#tb-user').title = t('tb.connecte', { u: nom });
  const adm = $('#nav-admin');
  adm.innerHTML = socleNavAdmin();                      // HTML du socle (libellés échappés par esc())
  adm.hidden = false;
  remplirMenuUtilisateur($('#menu-user'), moi);
}
function basculerMenu(ouvrir) {
  const menu = $('#menu-user'), bt = $('#tb-user');
  const ouvert = ouvrir === undefined ? menu.hidden : ouvrir;
  menu.hidden = !ouvert;
  bt.setAttribute('aria-expanded', String(ouvert));
  if (ouvert) { const p = $('[role="menuitem"]', menu); if (p) p.focus(); }
}
function fermerNavMobile() { document.body.classList.remove('nav-open'); $('#nav-scrim').hidden = true; }
let appliLancee = false, sessionExpiree = false, ancreRetour = '';
function entrerAppli(moi, a) {
  if (!moi) { afficherAcces(false, true); return; }
  sessionExpiree = false;
  majUtilisateur(moi);
  put($('#plein'));
  $('#plein').hidden = true;
  document.body.classList.remove('mode-plein');
  if (a && a !== '#' && a !== '#/' && location.hash !== a) history.replaceState(null, '', location.pathname + a);
  if (!appliLancee) {
    appliLancee = true;
    window.addEventListener('hashchange', () => { basculerMenu(false); router(); });
    setInterval(() => { if (!sessionExpiree && !document.hidden) rafraichirCompteurs(); }, 300000);
    setInterval(() => { if (!sessionExpiree && estAdmin()) chargerMaj(); }, 3600000);
  }
  if (estAdmin()) chargerMaj();
  api('/api/v1/health').then(s_ => { $('#tb-ver').textContent = 'v' + (s_.version || '?'); put($('#nav-foot'), t('nav.version', { v: s_.version || '?' })); }).catch(() => {});
  rafraichirCompteurs();
  router();
}
function sessionPerdue() {
  if (sessionExpiree || document.body.classList.contains('mode-plein')) return;
  sessionExpiree = true;
  ancreRetour = location.hash;
  if (K.vue && K.vue.detruire) K.vue.detruire();
  K.vue = null; K.seq++;
  basculerMenu(false);
  $$('.voile-dlg, .dlg').forEach(x => x.remove());
  afficherAcces(true);
}
async function afficherAcces(expiree = false, forcerConnexion = false) {
  document.body.classList.add('mode-plein');
  const plein = $('#plein');
  plein.hidden = false;
  let etat, statut = null;
  try {
    etat = await api('/api/v1/auth/methods', { publique: true });
    if (etat.needs_enrollment && !etat.connecte && !forcerConnexion) statut = await api('/api/v1/setup/status', { publique: true });
  } catch (e) {
    put(plein, h('div', { class: 'plein-erreur' }, blocErreur(e), bouton(t('commun.reessayer'), { ico: 'refresh', cls: 'btn-primary', onclick: () => afficherAcces(expiree) })));
    return;
  }
  const a = ancreRetour || location.hash;
  ancreRetour = '';
  if (etat.connecte) { entrerAppli(etat.connecte, a); return; }
  document.title = (statut ? t('wiz.titre_page') : t('cnx.titre')) + ' — kompendo';
  if (statut) ecranAssistant(plein, statut, { methodes: etat, surFin: (moi, vers) => entrerAppli(moi, vers || a) });
  else ecranConnexion(plein, etat, { ancre: a, expiree, surConnecte: moi => entrerAppli(moi, a) });
}
function demarrer() {
  traduirePage();
  const q = $('#tb-q');
  const indice = () => $('#tb-search').classList.toggle('rempli', !!q.value);
  q.addEventListener('input', indice);
  $('#tb-search').addEventListener('submit', ev => { ev.preventDefault(); const v = q.value.trim(); location.hash = ancre('search', { q: v }); });
  document.addEventListener('keydown', ev => {
    // « / » : aller à la recherche (hors champ de saisie)
    if (ev.key === '/' && !ev.ctrlKey && !ev.metaKey && !ev.altKey && !/^(INPUT|TEXTAREA|SELECT)$/.test((document.activeElement || {}).tagName || '') && !document.body.classList.contains('mode-plein')) { ev.preventDefault(); q.focus(); }
  });
  $('#nav-toggle').addEventListener('click', () => { const on = !document.body.classList.contains('nav-open'); document.body.classList.toggle('nav-open', on); $('#nav-scrim').hidden = !on; });
  $('#nav-scrim').addEventListener('click', fermerNavMobile);
  $('#nav-maj').addEventListener('click', () => { location.hash = '#/updates'; });
  $('#tb-user').addEventListener('click', ev => { ev.stopPropagation(); basculerMenu(); });
  $('#menu-user').addEventListener('click', ev => {
    ev.stopPropagation();
    const b = ev.target.closest('[data-act]');
    if (!b) return;
    basculerMenu(false);
    if (b.dataset.act === 'deconnexion') deconnecterSocle();
    else if (b.dataset.act === 'compte') ouvrirMonCompte();
    else if (b.dataset.act === 'apropos') location.hash = '#/about';
  });
  document.addEventListener('click', () => { if (!$('#menu-user').hidden) basculerMenu(false); });
  document.addEventListener('keydown', ev => { if (ev.key === 'Escape' && !$('#menu-user').hidden) { basculerMenu(false); $('#tb-user').focus(); } });
  const meta = () => { const m = document.querySelector('meta[name="color-scheme"]'); if (m) m.setAttribute('content', kyTheme.actuel() === 'clair' ? 'light' : 'dark'); };
  kyTheme.surChangement(meta); meta();
  const erreur = new URLSearchParams(location.search).get('erreur');
  if (erreur !== null) { ERREUR_RETOUR = erreur; history.replaceState(null, '', location.pathname + location.hash); }
  afficherAcces();
}

window.KOMPENDO = { sessionPerdue };
document.addEventListener('DOMContentLoaded', demarrer);
})();
