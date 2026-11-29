// A player's loot page on /player?p=<page>: what one player who's on the
// leaderboard by name has shared, from the GoldScout server
// (server/src/players.js). Names and links come from the site's search index,
// so they're in the page's language where players have recorded them, and only
// link to pages that exist. Everything from the server is written with
// textContent, never as HTML.
(function () {
  "use strict";
  var LOCAL = location.hostname === "localhost" || location.hostname === "127.0.0.1";
  var API = LOCAL ? "http://127.0.0.1:8799" : "https://api.wowgoldscout.com";   // local: wrangler dev
  var PAGE = /^[0-9a-f]{12}$/;
  var root = document.getElementById("player");
  var status = document.getElementById("player-status");
  if (!root || !status || !window.fetch) {
    return;
  }
  // German, Spanish and French pages (<html lang="de"> under /de/, "es" under /es/, "fr" under /fr/) show their
  // language; the rest English.
  var LANG = ["de", "es", "fr"].indexOf(document.documentElement.lang) >= 0 ? document.documentElement.lang : "en";
  var PREFIX = LANG === "en" ? "" : "/" + LANG;
  var LOCALE = { de: "de-DE", es: "es-ES", fr: "fr-FR" }[LANG] || "en-US";
  var TEXT = {
    de: {
      title: "Beute von {name}",
      facts: "Platz {rank} der Bestenliste · {kills} Kills in den Gemeinschaftsdaten · {mobs} Mobs · {items} Gegenstände",
      unranked: "{kills} Kills in den Gemeinschaftsdaten · {mobs} Mobs · {items} Gegenstände",
      updated: " · aktualisiert {ago}",
      minutes: "vor {n} Minuten",
      hours: "vor {n} Stunden",
      days: "vor {n} Tagen",
      filter: "Mobs, Gegenstände und Zonen filtern",
      mobs: "Mobs",
      items: "Gegenstände",
      fishing: "Angeln",
      mob: "Mob",
      zone: "Zone",
      level: "Stufe",
      kills: "Kills",
      picks: "Taschendiebstahl",
      drops: "Beute",
      item: "Gegenstand",
      times: "Mal",
      chance: "Chance",
      each: "je Mal",
      sources: "Quellen",
      best: "Beste Quelle",
      spot: "Stelle",
      catches: "Fänge",
      openWater: "Offenes Wasser",
      pool: "Fischschwarm",
      picked: "aus Taschen",
      none: "Nichts passt zu diesem Filter.",
      noPage: "Diese Seite gibt es nicht. Spieler bekommen eine Beuteseite, wenn sie sich in der Bestenliste zeigen lassen.",
      notYet: "Die Daten dieses Spielers sind noch nicht in den Gemeinschaftsdaten. Schau in einer Stunde noch einmal vorbei.",
      failed: "Die Seite konnte gerade nicht geladen werden. Versuch es in ein paar Minuten noch einmal.",
      unknownMob: "Mob {id}",
      unknownItem: "Gegenstand {id}"
    },
    es: {
      title: "Botín de {name}",
      facts: "Puesto {rank} en la clasificación · {kills} muertes en los datos de la comunidad · {mobs} criaturas · {items} objetos",
      unranked: "{kills} muertes en los datos de la comunidad · {mobs} criaturas · {items} objetos",
      updated: " · actualizado {ago}",
      minutes: "hace {n} min",
      hours: "hace {n} horas",
      days: "hace {n} días",
      filter: "Filtrar criaturas, objetos y zonas",
      mobs: "Criaturas",
      items: "Objetos",
      fishing: "Pesca",
      mob: "Criatura",
      zone: "Zona",
      level: "Nivel",
      kills: "Muertes",
      picks: "Robos",
      drops: "Botín",
      item: "Objeto",
      times: "Veces",
      chance: "Probabilidad",
      each: "por vez",
      sources: "Fuentes",
      best: "Mejor fuente",
      spot: "Lugar",
      catches: "Capturas",
      openWater: "Aguas abiertas",
      pool: "Banco de peces",
      picked: "robado",
      none: "Nada coincide con este filtro.",
      noPage: "Esta página no existe. Los jugadores tienen una página de botín cuando eligen aparecer en la clasificación.",
      notYet: "Los datos de este jugador aún no están en los datos de la comunidad. Vuelve dentro de una hora.",
      failed: "No se pudo cargar la página ahora mismo. Inténtalo de nuevo en unos minutos.",
      unknownMob: "Criatura {id}",
      unknownItem: "Objeto {id}"
    },
    fr: {
      title: "Butin de {name}",
      facts: "{rank}e du classement · {kills} victimes dans les données de la communauté · {mobs} monstres · {items} objets",
      unranked: "{kills} victimes dans les données de la communauté · {mobs} monstres · {items} objets",
      updated: " · mis à jour {ago}",
      minutes: "il y a {n} min",
      hours: "il y a {n} h",
      days: "il y a {n} jours",
      filter: "Filtrer les monstres, objets et zones",
      mobs: "Monstres",
      items: "Objets",
      fishing: "Pêche",
      mob: "Monstre",
      zone: "Zone",
      level: "Niveau",
      kills: "Victimes",
      picks: "Vols à la tire",
      drops: "Butin",
      item: "Objet",
      times: "Fois",
      chance: "Chance",
      each: "par fois",
      sources: "Sources",
      best: "Meilleure source",
      spot: "Lieu",
      catches: "Prises",
      openWater: "Eaux libres",
      pool: "Banc de poissons",
      picked: "volé",
      none: "Rien ne correspond à ce filtre.",
      noPage: "Cette page n'existe pas. Les joueurs ont une page de butin quand ils choisissent d'apparaître au classement.",
      notYet: "Les données de ce joueur ne sont pas encore dans les données de la communauté. Revenez dans une heure.",
      failed: "La page n'a pas pu être chargée. Réessayez dans quelques minutes.",
      unknownMob: "Monstre {id}",
      unknownItem: "Objet {id}"
    }
  }[LANG] || {
    title: "{name}'s loot",
    facts: "#{rank} on the leaderboard · {kills} kills in the community data · {mobs} mobs · {items} items",
    unranked: "{kills} kills in the community data · {mobs} mobs · {items} items",
    updated: " · updated {ago}",
    minutes: "{n} min ago",
    hours: "{n} hours ago",
    days: "{n} days ago",
    filter: "Filter mobs, items and zones",
    mobs: "Mobs",
    items: "Items",
    fishing: "Fishing",
    mob: "Mob",
    zone: "Zone",
    level: "Level",
    kills: "Kills",
    picks: "Pickpockets",
    drops: "Drops",
    item: "Item",
    times: "Times",
    chance: "Chance",
    each: "each time",
    sources: "Sources",
    best: "Best source",
    spot: "Spot",
    catches: "Catches",
    openWater: "Open water",
    pool: "Fishing pool",
    picked: "picked",
    none: "Nothing matches this filter.",
    noPage: "There's no such page. Players get a loot page when they choose to appear on the leaderboard.",
    notYet: "This player's data isn't in the community data yet. Check back in an hour.",
    failed: "The page couldn't be loaded right now. Try again in a few minutes.",
    unknownMob: "Mob {id}",
    unknownItem: "Item {id}"
  };

  var page = new URLSearchParams(location.search).get("p") || "";
  if (!PAGE.test(page)) {
    status.textContent = TEXT.noPage;
    return;
  }
  // The language links keep pointing at this player.
  Array.prototype.forEach.call(document.querySelectorAll("a.lang-switch"), function (a) {
    a.href = a.getAttribute("href").split("?")[0] + "?p=" + page;
  });

  function el(tag, text, cls) {
    var node = document.createElement(tag);
    if (text !== undefined && text !== null) {
      node.textContent = text;
    }
    if (cls) {
      node.className = cls;
    }
    return node;
  }

  function number(n) {
    return Number(n || 0).toLocaleString(LOCALE);
  }

  function percent(part, whole) {
    if (!whole) {
      return "";
    }
    var value = 100 * part / whole;
    return value.toLocaleString(LOCALE, { maximumFractionDigits: value < 1 ? 2 : value < 10 ? 1 : 0 }) + "%";
  }

  function ago(unix) {
    var minutes = Math.max(0, Math.round((Date.now() / 1000 - unix) / 60));
    if (minutes < 90) {
      return TEXT.minutes.replace("{n}", minutes);
    }
    return minutes < 48 * 60 ? TEXT.hours.replace("{n}", Math.round(minutes / 60)) :
      TEXT.days.replace("{n}", Math.round(minutes / 1440));
  }

  function fill(template, values) {
    return template.replace(/\{(\w+)\}/g, function (_, key) {
      return values[key];
    });
  }

  // path -> name from the search index: the first entry for a path is in the page's language.
  var pages = {};

  function named(kind, id, fallback, unknown) {
    var path = PREFIX + "/" + kind + "/" + id;
    var name = pages[path] || fallback || unknown.replace("{id}", id);
    if (!pages[path]) {
      return { node: el("span", name), name: name };
    }
    var a = el("a", name);
    a.href = path;
    return { node: a, name: name };
  }

  function levels(low, high) {
    if (!low) {
      return "";
    }
    return high && high !== low ? low + "–" + high : String(low);
  }

  function head(table, labels) {
    var tr = el("tr");
    labels.forEach(function (label) {
      tr.appendChild(el("th", label[0], label[1]));
    });
    var thead = el("thead");
    thead.appendChild(tr);
    table.appendChild(thead);
    var tbody = el("tbody");
    table.appendChild(tbody);
    return tbody;
  }

  function section(title, count) {
    var h2 = el("h2", title + " (" + number(count) + ")");
    root.appendChild(h2);
    var wrap = el("div", null, "table-wrap");
    var table = el("table");
    wrap.appendChild(table);
    root.appendChild(wrap);
    return { title: h2, label: title, total: count, table: table, wrap: wrap };
  }

  // One mob's drops, under its row once opened.
  function dropList(mob, itemName) {
    var list = el("table", null, "player-drops");
    var body = head(list, [[TEXT.item], [TEXT.times, "num"], [TEXT.chance, "num"], [TEXT.each, "num"]]);
    function rows(drops, attempts, picked) {
      drops.slice().sort(function (a, b) {
        return b[1] - a[1] || a[0] - b[0];
      }).forEach(function (drop) {
        var tr = el("tr");
        var td = el("td");
        td.appendChild(itemName(drop[0]).node);
        if (picked) {
          td.appendChild(el("span", " · " + TEXT.picked, "small"));
        }
        tr.appendChild(td);
        tr.appendChild(el("td", number(drop[1]), "num"));
        tr.appendChild(el("td", percent(drop[1], attempts), "num"));
        tr.appendChild(el("td", drop[1] ? (drop[2] / drop[1]).toLocaleString(LOCALE, { maximumFractionDigits: 1 }) : "",
          "num"));
        body.appendChild(tr);
      });
    }
    rows(mob.drops, mob.kills, false);
    rows(mob.picks, mob.picked, true);
    return list;
  }

  function render(data) {
    var player = data.player || {};
    var itemName = function (id) {
      return named("item", id, (data.items || {})[id], TEXT.unknownItem);
    };
    var mobs = (data.mobs || []).map(function (m) {
      var zone = m[6] ? named("zone", m[6], (data.maps || {})[m[6]], "") : { node: el("span", ""), name: "" };
      return { npc: m[0], label: named("mob", m[0], m[1], TEXT.unknownMob), zone: zone, kills: m[2], picked: m[3],
               level: levels(m[4], m[5]), drops: m[7] || [], picks: m[8] || [] };
    }).sort(function (a, b) {
      return (b.kills + b.picked) - (a.kills + a.picked) || a.npc - b.npc;
    });

    // Items: every drop added up over this player's mobs, with the mob that drops it most often.
    var items = {};
    mobs.forEach(function (mob) {
      [[mob.drops, mob.kills], [mob.picks, mob.picked]].forEach(function (pair) {
        pair[0].forEach(function (drop) {
          var entry = items[drop[0]] || (items[drop[0]] = { id: drop[0], times: 0, sources: 0, best: null, rate: -1 });
          entry.times += drop[1];
          entry.sources += 1;
          var rate = pair[1] ? drop[1] / pair[1] : 0;
          if (rate > entry.rate) {
            entry.rate = rate;
            entry.best = mob;
          }
        });
      });
    });
    var itemList = Object.keys(items).map(function (id) {
      var entry = items[id];
      entry.label = itemName(entry.id);
      return entry;
    }).sort(function (a, b) {
      return b.times - a.times || a.id - b.id;
    });

    var kills = mobs.reduce(function (sum, mob) {
      return sum + mob.kills;
    }, 0);
    var name = player.name || "";
    document.title = fill(TEXT.title, { name: name }) + " · GoldScout";
    root.appendChild(el("h1", fill(TEXT.title, { name: name })));
    var facts = fill(player.rank ? TEXT.facts : TEXT.unranked, {
      rank: number(player.rank), kills: number(player.kills || kills), mobs: number(mobs.length),
      items: number(itemList.length)
    });
    root.appendChild(el("p", facts + (player.updated ? TEXT.updated.replace("{ago}", ago(player.updated)) : ""),
      "facts"));

    var box = el("div", null, "site-search player-filter");
    var input = el("input");
    input.type = "search";
    input.placeholder = TEXT.filter;
    input.setAttribute("aria-label", TEXT.filter);
    box.appendChild(input);
    root.appendChild(box);
    var nothing = el("p", TEXT.none, "small");
    nothing.hidden = true;
    root.appendChild(nothing);

    // Mobs, biggest first; a row opens to its drops.
    var mobSection = section(TEXT.mobs, mobs.length);
    var mobBody = head(mobSection.table, [[TEXT.mob], [TEXT.zone], [TEXT.level, "num"], [TEXT.kills, "num"],
      [TEXT.picks, "num"], [TEXT.drops]]);
    mobs.forEach(function (mob) {
      var tr = el("tr", null, "player-mob");
      var first = el("td");
      var toggle = el("button", "▸", "player-open");
      toggle.type = "button";
      toggle.setAttribute("aria-expanded", "false");
      first.appendChild(toggle);
      first.appendChild(mob.label.node);
      tr.appendChild(first);
      var zoneCell = el("td");
      zoneCell.appendChild(mob.zone.node);
      tr.appendChild(zoneCell);
      tr.appendChild(el("td", mob.level, "num"));
      tr.appendChild(el("td", number(mob.kills), "num"));
      tr.appendChild(el("td", mob.picked ? number(mob.picked) : "", "num"));
      var top = mob.drops.concat(mob.picks).slice().sort(function (a, b) {
        return b[1] - a[1];
      }).slice(0, 3).map(function (drop) {
        return itemName(drop[0]).name;
      });
      tr.appendChild(el("td", top.join(", "), "small"));
      var detail = el("tr", null, "player-detail");
      detail.hidden = true;
      var cell = el("td");
      cell.colSpan = 6;
      detail.appendChild(cell);
      tr.addEventListener("click", function (event) {   // the whole row opens it, except its links
        if (event.target.closest && event.target.closest("a")) {
          return;
        }
        if (!cell.firstChild) {
          cell.appendChild(dropList(mob, itemName));
        }
        detail.hidden = !detail.hidden;
        toggle.textContent = detail.hidden ? "▸" : "▾";
        toggle.setAttribute("aria-expanded", String(!detail.hidden));
      });
      mob.row = tr;
      mob.detail = detail;
      mob.text = [mob.label.name, mob.zone.name].concat(mob.drops.concat(mob.picks).map(function (drop) {
        return itemName(drop[0]).name;
      })).join(" ").toLowerCase();
      mobBody.appendChild(tr);
      mobBody.appendChild(detail);
    });

    // Items, most often looted first.
    var itemSection = section(TEXT.items, itemList.length);
    var itemBody = head(itemSection.table, [[TEXT.item], [TEXT.times, "num"], [TEXT.sources, "num"], [TEXT.best]]);
    itemList.forEach(function (entry) {
      var tr = el("tr");
      var first = el("td");
      first.appendChild(entry.label.node);
      tr.appendChild(first);
      tr.appendChild(el("td", number(entry.times), "num"));
      tr.appendChild(el("td", number(entry.sources), "num"));
      var best = el("td");
      if (entry.best) {
        best.appendChild(named("mob", entry.best.npc, entry.best.label.name, TEXT.unknownMob).node);
        best.appendChild(el("span", " · " + percent(entry.rate, 1), "small"));
      }
      tr.appendChild(best);
      entry.row = tr;
      entry.text = [entry.label.name, entry.best ? entry.best.label.name : ""].join(" ").toLowerCase();
      itemBody.appendChild(tr);
    });

    // Fishing, by zone and spot, if this player has fished.
    var spots = (data.fishing || []).map(function (f) {
      var zone = named("zone", f[0], (data.maps || {})[f[0]], "");
      return { zone: zone, spot: f[1] ? TEXT.pool : TEXT.openWater, catches: f[2], items: f[3] || [] };
    }).sort(function (a, b) {
      return b.catches - a.catches;
    });
    var fishSection = null;
    if (spots.length) {
      fishSection = section(TEXT.fishing, spots.length);
      var fishBody = head(fishSection.table, [[TEXT.zone], [TEXT.spot], [TEXT.catches, "num"], [TEXT.drops]]);
      spots.forEach(function (spot) {
        var tr = el("tr");
        var first = el("td");
        first.appendChild(spot.zone.node);
        tr.appendChild(first);
        tr.appendChild(el("td", spot.spot));
        tr.appendChild(el("td", number(spot.catches), "num"));
        var caught = spot.items.slice().sort(function (a, b) {
          return b[1] - a[1];
        }).slice(0, 4).map(function (item) {
          return itemName(item[0]).name + " · " + percent(item[1], spot.catches);
        });
        tr.appendChild(el("td", caught.join(", "), "small"));
        spot.row = tr;
        spot.text = [spot.zone.name].concat(spot.items.map(function (item) {
          return itemName(item[0]).name;
        })).join(" ").toLowerCase();
        fishBody.appendChild(tr);
      });
    }

    input.addEventListener("input", function () {
      var words = input.value.toLowerCase().split(/\s+/).filter(Boolean);
      function match(text) {
        return words.every(function (word) {
          return text.indexOf(word) >= 0;
        });
      }
      var shown = 0;
      [[mobs, mobSection], [itemList, itemSection], [spots, fishSection]].forEach(function (pair) {
        if (!pair[1]) {
          return;
        }
        var count = 0;
        pair[0].forEach(function (entry) {
          var visible = match(entry.text);
          entry.row.hidden = !visible;
          if (entry.detail && !visible) {
            entry.detail.hidden = true;
          }
          count += visible ? 1 : 0;
        });
        pair[1].title.hidden = pair[1].wrap.hidden = count === 0;
        pair[1].title.textContent = pair[1].label + " (" + (count === pair[1].total ? number(count) :
          number(count) + " / " + number(pair[1].total)) + ")";
        shown += count;
      });
      nothing.hidden = shown > 0;
    });
    status.hidden = true;
  }

  var index = fetch(LANG === "en" ? "/search.json" : "/search-" + LANG + ".json").then(function (response) {
    return response.ok ? response.json() : [];
  }).catch(function () {
    return [];
  });
  fetch(API + "/v1/players/" + page).then(function (response) {
    if (response.status === 404) {
      return response.json().catch(function () {
        return {};
      }).then(function (body) {
        throw new Error(body.reason === "not-yet" ? "notYet" : "noPage");
      });
    }
    if (!response.ok) {
      throw new Error("failed");
    }
    return response.json();
  }).then(function (data) {
    return index.then(function (entries) {
      (entries || []).forEach(function (entry) {
        if (!(entry[1] in pages)) {
          pages[entry[1]] = entry[0];
        }
      });
      render(data);
    });
  }).catch(function (error) {
    status.textContent = TEXT[error.message] || TEXT.failed;
  });
})();
