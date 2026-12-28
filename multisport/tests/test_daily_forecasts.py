import copy
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from multisport.daily_forecasts import publish,latest,_directory
from multisport.daily_pipeline import run, soccer_source, coverage_bindings
from multisport.data_lineage import digest
from multisport.tests.test_forecast_revisions import source


class DailyTests(unittest.TestCase):
    def test_all_sport_real_output_shapes_and_revision_cohort_changes(self):
        with tempfile.TemporaryDirectory() as d:
            for sport in ('nba','nfl','nhl','soccer','tennis'):
                s=source(sport)
                # Real NHL CLI emits events, not games; NFL publishes this exact field.
                if sport=='nhl':s['events']=s.pop('games')
                if sport=='nfl':
                    s['events'][0].pop('forecast_probabilities');s['events'][0]['historical_elo_candidate']=.55
                first=publish(sport,s,d)
                self.assertEqual(first['events'][0]['stage'],'initial')
                self.assertEqual(publish(sport,s,d)['events'][0]['status'],'reused')
                s['as_of_utc']='2026-11-06T11:00:00Z'
                key='predictions' if sport=='nba' else 'events'
                s[key].append(dict(s[key][0],event_id='2',game_id='2'))
                revised=publish(sport,s,d)
                self.assertEqual([e['stage'] for e in revised['events']],['update','initial'])
                self.assertEqual(latest(_directory(d,sport,'1'))['revision'],2)
                # A fixture leaving the slate does not break remaining event chains.
                s['as_of_utc']='2026-11-06T12:00:00Z';s[key]=s[key][1:]
                self.assertEqual(publish(sport,s,d)['events'][0]['revision'],2)

    def test_source_digest_covers_archived_event_payload(self):
        with tempfile.TemporaryDirectory() as d:
            s=source('nba')
            publish('nba',s,d)
            snap=latest(_directory(d,'nba','1'))
            self.assertEqual(snap['source_output_sha256_scope'],'event')
            self.assertEqual(snap['source_output_sha256'],digest(snap['source_model_output']))
            self.assertNotEqual(snap['source_output_sha256'],digest(s))

    def test_missing_source_retains_archive_and_final_is_not_confirmation(self):
        with tempfile.TemporaryDirectory() as d:
            s=source('nba',stamp='2026-11-06T10:00:00Z')
            s['predictions'][0]['start_utc']='2026-11-06T10:15:00Z'
            first=publish('nba',s,d)
            self.assertEqual(first['events'][0]['stage'],'final_pregame')
            s['as_of_utc']='2026-11-06T10:05:00Z';s['predictions'][0].pop('forecast_probabilities')
            result=publish('nba',s,d)
            self.assertEqual(result['events'][0]['status'],'no_source_probability')
            old=latest(_directory(d,'nba','1'))
            self.assertEqual(old['revision'],1)
            self.assertEqual(result['events'][0]['latest_snapshot_sha256'],old['content_sha256'])

    def test_failure_isolated_and_no_tennis_probability_invented(self):
        now=datetime.now(timezone.utc);start=(now+timedelta(days=1)).isoformat()
        feed={'games':[{'id':sport,'sport':sport,'start_utc':start,'status':'STATUS_SCHEDULED',
                        'home':'A','away':'B','completed':False} for sport in ('nba','nfl','nhl','soccer','tennis')]}
        def provider(sport,games,asof,*args):
            if sport=='nhl':raise ValueError('standings unavailable')
            s=source(sport,stamp=asof)
            if sport=='nba':
                s['content_sha256']='current-baseline'
                Path(args[0]).joinpath('nba-current.integration.json').write_text(json.dumps(
                    {'baseline_snapshot_sha256':'current-baseline','integrated_research_games':0}))
                Path(args[0]).joinpath('nba-stale.integration.json').write_text(json.dumps(
                    {'baseline_snapshot_sha256':'old-baseline','integrated_research_games':99}))
            key='predictions' if sport=='nba' else 'games' if sport=='nhl' else 'events'
            e=s[key][0];e.update(start_utc=start,event_id=sport,game_id=sport)
            if sport=='tennis':e.pop('forecast_probabilities')
            return s
        with tempfile.TemporaryDirectory() as d:
            result=run(feed,d,d,provider)
            self.assertEqual(result['sports']['nba']['fixtures_with_forecast'],1)
            self.assertEqual([r['integrated_research_games'] for r in result['sports']['nba']['sporting_integration']],[0])
            self.assertEqual(result['sports']['nhl']['status'],'source_error')
            self.assertEqual(result['sports']['tennis']['missing_baseline_fixture_ids'],['tennis'])
            self.assertEqual(result['status'],'partial_source_failure')

    def test_empty_day_still_produces_persistable_archive_directory(self):
        with tempfile.TemporaryDirectory() as d:
            archive=Path(d)/'archive'
            result=run({'games':[]},archive,d,lambda *args: self.fail('No source request needed'))
            self.assertTrue(archive.is_dir())
            self.assertTrue(all(s['status']=='no_pending_fixtures' for s in result['sports'].values()))
            self.assertEqual(result['status'],'completed')

    def test_live_publication_never_archives_a_post_start_replay(self):
        with tempfile.TemporaryDirectory() as d:
            s=source('nba');s['predictions'][0]['start_utc']='2026-11-06T10:30:00Z'
            result=publish('nba',s,d,live_only=True)
            self.assertEqual(result['events'][0]['status'],'event_started')
            self.assertIsNone(latest(_directory(d,'nba','1')))

    def test_conflicting_same_cutoff_and_broken_chain_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            s=source('nba');publish('nba',s,d)
            s['predictions'][0]['forecast_probabilities']={'home':.7,'away':.3}
            with self.assertRaisesRegex(ValueError,'identical'):publish('nba',s,d)
            p=_directory(d,'nba','1')/'000001.json';p.write_text('{}')
            with self.assertRaisesRegex(ValueError,'digest'):publish('nba',s,d)


class SoccerDailyTests(unittest.TestCase):
    def test_683_calendar_only_never_fits_epl_or_uses_same_named_league(self):
        from unittest.mock import patch
        games=[{'id':'1','home':'A','away':'B','country':'England','league':'Championship',
                'competition_id':'eng.2','start_utc':'2026-11-07T15:00:00Z'},
               {'id':'2','home':'A','away':'B','country':'England','league':'Premier League',
                'competition_id':'eng.2','start_utc':'2026-11-07T15:00:00Z'}]
        with tempfile.TemporaryDirectory() as d, patch('soccer.data.load_history',side_effect=AssertionError('No EPL fit')):
            result=soccer_source(games,'2026-11-06T10:00:00Z',d)
        self.assertTrue(all('probabilities' not in g for g in result['events']))
        self.assertTrue(all('calendar-only' in g['missing_baseline_reason'] for g in result['events']))

    def test_683_incomplete_empty_soccer_calendar_is_not_no_games(self):
        with tempfile.TemporaryDirectory() as d:
            report=run({'games':[],'errors':[{'sport':'soccer','competition_id':'eng.2','error':'unavailable'}]},
                       d,d,lambda *args: self.fail('No source request needed'))
        self.assertEqual(report['sports']['soccer']['status'],'source_error')
        self.assertEqual(report['sports']['nba']['status'],'no_pending_fixtures')

    def test_existing_model_only_maps_supported_league_and_team_identities(self):
        from unittest.mock import patch
        rows=[{'date':'2026-01-01','home':'Arsenal FC','away':'Chelsea FC','hg':2,'ag':1},
              {'date':'2026-01-02','home':'Chelsea FC','away':'Arsenal FC','hg':1,'ag':1}]
        games=[{'id':'1','home':'Arsenal','away':'Chelsea','league':'Premier League','start_utc':'2026-11-07T15:00:00Z'},
               {'id':'2','home':'Arsenal','away':'Chelsea','league':'La Liga','start_utc':'2026-11-07T15:00:00Z'},
               {'id':'3','home':'Arsenal','away':'Unknown','league':'Premier League','start_utc':'2026-11-07T15:00:00Z'}]
        with tempfile.TemporaryDirectory() as d, patch('soccer.data.load_history',return_value=(rows,[])):
            result=soccer_source(games,'2026-11-06T10:00:00Z',d)
            self.assertAlmostEqual(sum(result['events'][0]['probabilities']),1)
            self.assertNotIn('probabilities',result['events'][1])
            self.assertNotIn('probabilities',result['events'][2])
            # An unchanged source/model policy reuses its fitted model.
            with patch('soccer.poisson.fit',side_effect=AssertionError('Do not refit unchanged model')):
                self.assertEqual(result,soccer_source(games,'2026-11-06T10:00:00Z',d))


class ProviderBindingTests(unittest.TestCase):
    def test_nhl_provider_ids_need_unique_teams_and_exact_start(self):
        games=[{'id':'espn-1','home':'Buffalo Sabres','away':'Columbus Blue Jackets','start_utc':'2026-11-07T00:00:00Z'}]
        row={'event_id':'nhl-1','home_team':'BUF','away_team':'CBJ','start_utc':'2026-11-07T00:00:00+00:00'}
        sources=[{'events':[row]}]
        publications=[{'events':[{'event_id':'nhl-1','status':'reused'}]}]
        bindings,missing=coverage_bindings('nhl',games,sources,publications)
        self.assertEqual(missing,[])
        self.assertEqual(bindings[0]['forecast_event_id'],'nhl-1')
        for field,value in [('home_team','CBJ'),('start_utc','2026-11-07T00:01:00Z')]:
            changed=copy.deepcopy(sources);changed[0]['events'][0][field]=value
            self.assertEqual(coverage_bindings('nhl',games,changed,publications)[1],['espn-1'])
        sources[0]['events'].append(dict(row,event_id='nhl-duplicate'))
        self.assertEqual(coverage_bindings('nhl',games,sources,publications)[1],['espn-1'])
