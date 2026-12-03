(function(scope){
 'use strict';
 function select(snapshot,game){
  if(snapshot?.kind!=='nhl_match_context_v1'||!Number.isFinite(Date.parse(snapshot.as_of_utc))||!Array.isArray(snapshot.games))return null;
  const rows=snapshot.games.filter(r=>String(r.game_id)===String(game.game_id)&&r.home===game.home&&r.away===game.away&&r.start_utc===game.start_utc);
  if(rows.length!==1||Date.parse(snapshot.as_of_utc)>=Date.parse(game.start_utc))return null;
  return rows[0];
 }
 const api={select};
 if(typeof module!=='undefined')module.exports=api;
 if(typeof document==='undefined')return;
 let snapshot=null,rotowire=null,projectedLineups=null;
 api.ready=fetch('./data/nhl-match-context.json',{cache:'no-store'}).then(r=>{if(!r.ok)throw Error();return r.json();}).then(data=>{snapshot=data;}).catch(()=>{});
 api.rotowireReady=fetch('./data/nhl-rotowire-pregame-latest.json',{cache:'no-store'}).then(r=>{if(!r.ok)throw Error();return r.json();}).then(data=>{rotowire=data;}).catch(()=>{});
 api.projectedLineupsReady=fetch('./data/nhl-projected-lineups-latest.json',{cache:'no-store'}).then(r=>{if(!r.ok)throw Error();return r.json();}).then(data=>{projectedLineups=data;}).catch(()=>{});
 const make=(tag,text,cls)=>{const el=document.createElement(tag);if(text!==undefined)el.textContent=text;if(cls)el.className=cls;return el;};
 const time=value=>new Date(value).toLocaleString('es-CL',{timeZone:'America/Santiago',dateStyle:'short',timeStyle:'short'});
 const normalizedName=value=>String(value||'').normalize('NFD').replace(/[\\u0300-\\u036f]/g,'').toLowerCase().replace(/[^a-z0-9]+/g,' ').trim();
 function otherGoalieLine(teamData,row,team){
  const names=Array.isArray(teamData?.goalies)?teamData.goalies.filter(name=>typeof name==='string'&&name.trim()):[];
  const provider=row?.teams?.[team]?.goalie;
  if(!provider?.name)return names.length?'Arqueros listados en la ficha NHL: '+names.join(' / '):'Arqueros: por informar';
  const primary=normalizedName(provider.resolved_name||provider.name);
  const others=names.filter(name=>normalizedName(name)!==primary);
  return others.length?'Otros arqueros listados en la ficha NHL: '+others.join(' / '):'';
 }
 function rotowireGame(game){
  if(rotowire?.kind!=='nhl_rotowire_reconciled_pregame_v475'||!Array.isArray(rotowire.games))return null;
  const rows=rotowire.games.filter(row=>String(row.game_id)===String(game.game_id)&&row.home===game.home&&row.away===game.away&&row.start_utc===game.start_utc&&row.status==='observed');
  if(rows.length!==1||!rotowire.captured_at_utc||Date.parse(rotowire.captured_at_utc)>=Date.parse(game.start_utc))return null;
  return rows[0];
 }
 function rotowireGoalieText(row,team){
  const goalie=row?.teams?.[team]?.goalie;
  if(!goalie?.name)return 'RotoWire: sin arquero identificado';
  const status=String(goalie.reported_status||'').toUpperCase();
  const label={CONFIRMED:'confirmado por RotoWire',LIKELY:'probable según RotoWire',EXPECTED:'esperado según RotoWire',DTD:'día a día según RotoWire',OUT:'fuera según RotoWire','IR-LT':'lista de lesionados según RotoWire'}[status]||'estado no indicado por RotoWire';
  return 'RotoWire: '+goalie.resolved_name+' · '+label;
 }
 function projectedGame(game){
  if(projectedLineups?.kind!=='nhl_pregame_player_evidence_v1'||!Array.isArray(projectedLineups.games))return null;
  const rows=projectedLineups.games.filter(row=>String(row.game_id)===String(game.game_id)&&row.home===game.home&&row.away===game.away&&row.start_utc===game.start_utc);
  if(rows.length!==1)return null;
  const row=rows[0],captured=row.feature_as_of_utc||projectedLineups.as_of_utc;
  if(!captured||!Number.isFinite(Date.parse(captured))||Date.parse(captured)>=Date.parse(game.start_utc))return null;
  if(!row.editorial_source?.url?.startsWith('https://www.nhl.com/news/'))return null;
  return row;
 }
 function namesOf(items){return Array.isArray(items)?items.map(item=>typeof item==='string'?item:item?.name||'').filter(Boolean):[];}
 function appendProjectedLineup(parent,row){
  const detail=make('details',undefined,'nhl-context-lines');
  detail.append(make('summary','Líneas ofensivas, pares defensivos y scratches · NHL.com'));
  const grid=make('div',undefined,'nhl-context-summary');
  for(const team of [row.away,row.home]){
   const sourceTeam=row.teams?.[team]?.projected,box=make('section');
   box.append(make('h5',team+' · Proyección NHL.com'));
   for(const [key,label] of [['forwards','Líneas ofensivas'],['defense','Pares defensivos']]){
    box.append(make('h6',label));
    const lines=sourceTeam?.[key];
    if(!Array.isArray(lines)||!lines.length)box.append(make('p','Sin dato en la captura'));
    else{const list=make('ol');lines.forEach((line,index)=>list.append(make('li',(key==='forwards'?'Línea ':'Par ')+(index+1)+': '+namesOf(line).join(' · '))));box.append(list);}
   }
   const scratches=sourceTeam?.scratches,injuries=sourceTeam?.injuries;
   box.append(make('p',Array.isArray(scratches)?(scratches.length?'Scratches reportados: '+namesOf(scratches).join(', '):'Sin scratches reportados'): 'Scratches: por informar'));
   box.append(make('p',Array.isArray(injuries)?(injuries.length?'Lesionados reportados: '+namesOf(injuries).join(', '):'Sin lesionados reportados'):'Lesionados: por informar'));
   grid.append(box);
  }
  detail.append(grid,make('p','Alineación proyectada por NHL.com; puede cambiar y no equivale a confirmación final. Captura '+time(row.feature_as_of_utc||projectedLineups.as_of_utc)+' · Chile.','daily-source'));
  const link=make('a','Abrir proyección diaria de NHL.com');link.href=row.editorial_source.url;link.target='_blank';link.rel='noopener noreferrer';detail.append(link);
  parent.append(detail);
 }
 api.create=game=>{
  const root=make('section',undefined,'nhl-match-context'),data=select(snapshot,game),rw=rotowireGame(game),editorial=projectedGame(game);
  root.append(make('p',data?['Recinto: '+(data.venue||'Por informar'),data.city].filter(Boolean).join(' · '):'Recinto: pendiente de actualización','nhl-context-venue'));
  if(!data){
   if(rw){
    root.append(make('p','Ficha oficial de contexto pendiente; se muestran las observaciones pregame disponibles.','daily-source'));
    const summary=make('div',undefined,'nhl-context-summary');
    for(const team of [game.away,game.home]){const box=make('div');box.append(make('strong',team),make('p',rotowireGoalieText(rw,team)),make('p','Estado informado por RotoWire; no es confirmación directa del club.','daily-source'));summary.append(box);}
    root.append(summary);
   }else root.append(make('p','Sin ficha de porteros o contexto para este encuentro.','daily-source'));
   if(editorial)appendProjectedLineup(root,editorial);
   if(rw?.source?.url){const link=make('a','Ver fuente RotoWire');link.href=rw.source.url;link.target='_blank';link.rel='noopener noreferrer';root.append(link);}
   return root;
  }
  root.append(make('p','Ficha actualizada: '+time(snapshot.as_of_utc)+' · Chile'+(Date.now()-Date.parse(snapshot.as_of_utc)>90*60000?' · Puede haber cambios posteriores':''),'daily-source'));
  const summary=make('div',undefined,'nhl-context-summary');
  for(const team of [game.away,game.home]){
   const t=data.teams?.[team],projected=editorial?.teams?.[team]?.projected,box=make('div');
   box.append(make('strong',team),make('p',rw?rotowireGoalieText(rw,team):'Arquero titular: sin confirmar'));
   if(rw)box.append(make('p','Estado informado por RotoWire; no equivale a confirmación directa del club.','daily-source'));
   const goalieLine=otherGoalieLine(t,rw,team);if(goalieLine)box.append(make('p',goalieLine));
   const injuries=projected?.injuries??t?.injuries;
   box.append(make('p',Array.isArray(injuries)?(injuries.length?'Lesionados reportados: '+namesOf(injuries).join(', '):'Lesionados: ninguno reportado por la fuente'):'Lesionados: por informar'));
   summary.append(box);
  }
  root.append(summary);
  if(editorial)appendProjectedLineup(root,editorial);
  else{
   const detail=make('details',undefined,'nhl-context-lines');detail.append(make('summary','Ver líneas de ataque, defensa y árbitros'));
   const grid=make('div',undefined,'nhl-context-summary');
   for(const team of [game.away,game.home]){
    const t=data.teams?.[team],box=make('section');box.append(make('h5',team+' · Alineación proyectada'));
    for(const [key,label] of [['forwards','Ataque'],['defense','Defensa']]){box.append(make('h6',label));const lines=t?.[key];if(!Array.isArray(lines)||!lines.length)box.append(make('p','Por informar'));else{const list=make('ol');for(const names of lines)list.append(make('li',namesOf(names).join(' · ')));box.append(list);}}
    const scratches=t?.scratches;box.append(make('p',Array.isArray(scratches)?(scratches.length?'Descartados reportados: '+namesOf(scratches).join(', '):'Sin descartados reportados'):'Descartados: por informar'));grid.append(box);
   }
   detail.append(grid,make('p','Árbitros: '+(data.referees?.join(' / ')||'Por informar')),make('p','Jueces de línea: '+(data.linesmen?.join(' / ')||'Por informar')));
   detail.append(make('p','La alineación es proyectada. El orden de los arqueros no confirma al titular. Las probabilidades publicadas siguen usando el modelo histórico.','daily-source'));root.append(detail);
  }
  if(rw?.source?.url){const link=make('a','Ver captura RotoWire de arqueros');link.href=rw.source.url;link.target='_blank';link.rel='noopener noreferrer';root.append(link);}
  return root;
 };
 scope.PulsoNhlContext=api;
})(typeof window==='undefined'?globalThis:window);
