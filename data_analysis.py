"""Small helper to query the MCSR Ranked REST API.

Usage examples:
  python data_analysis.py --user RED_LIME
  python data_analysis.py --recent --count 5

See https://docs.mcsrranked.com/ for full API reference.
"""

from typing import Any, Dict, Optional
import requests
import json
import math
import csv
import time
from datetime import datetime

BASE_URL = "https://api.mcsrranked.com"

def get(path: str, params: Optional[Dict[str, Any]] = None, private_key: Optional[str] = None) -> Any:
	"""Perform a GET request to the MCSR API and return parsed JSON.

	Raises `requests.HTTPError` on non-2xx responses.
	"""
	url = BASE_URL.rstrip('/') + '/' + path.lstrip('/')
	headers = {}
	if private_key:
		headers['Private-Key'] = private_key
	resp = requests.get(url, params=params, headers=headers, timeout=10)
	resp.raise_for_status()
	return resp.json()


def get_recent_match_ids_paginated(total: int = 400, per_page: int = 100, match_type: Optional[int] = None,
					 private_key: Optional[str] = None) -> list[int]:
	"""Fetch up to `total` recent match IDs using pagination."""
	if per_page <= 0 or per_page > 100:
		per_page = 100
	collected_ids: list[int] = []
	before = None
	while len(collected_ids) < total:
		params: Dict[str, Any] = {'count': per_page}
		if match_type is not None:
			params['type'] = match_type
		if before is not None:
			params['before'] = before
		resp = get('/matches', params=params, private_key=private_key)
		data = resp.get('data') if isinstance(resp, dict) and 'data' in resp else resp
		if not data:
			break
		page = data if isinstance(data, list) else []
		if not page:
			break
		for match in page:
			if isinstance(match, dict) and 'id' in match:
				collected_ids.append(match['id'])
		try:
			last_id = page[-1].get('id')
		except Exception:
			break
		if not last_id:
			break
		before = last_id
		if len(page) < per_page:
			break
	return collected_ids[:total]


def get_match_info(match_id: int, private_key: Optional[str] = None) -> Dict[str, Any]:
	"""Fetch detailed match info from `/matches/{match_id}`."""
	resp = get(f"/matches/{match_id}", private_key=private_key)
	return resp.get('data') if isinstance(resp, dict) and 'data' in resp else {}


def get_match_winner_uuid(match: Dict[str, Any]) -> Optional[str]:
	"""Return the winner UUID for a match, if available."""
	result = match.get('result')
	if isinstance(result, dict):
		return result.get('uuid')
	return None


def get_winner_timeline_events(match: Dict[str, Any]) -> list[Dict[str, Any]]:
	"""Return timeline events for the winning player."""
	winner_uuid = get_match_winner_uuid(match)
	if not winner_uuid:
		return []
	return [
		{
			'type': event.get('type'),
			'time_ms': event.get('time'),
			'time_s': event.get('time') / 1000.0 if isinstance(event.get('time'), (int, float)) else None,
			'uuid': event.get('uuid'),
		}
		for event in match.get('timelines', [])
		if event.get('uuid') == winner_uuid
	]


def get_winner_match_elo(match: Dict[str, Any]) -> Optional[int]:
	"""Extract the winner's Elo from match-level fields."""
	winner_uuid = get_match_winner_uuid(match)
	if not winner_uuid:
		return None
	# Prefer the player profile Elo if present.
	for player in match.get('players') or []:
		if player.get('uuid') == winner_uuid and player.get('eloRate') is not None:
			return player.get('eloRate')
	# Fallback to the Elo recorded in changes data.
	for change in match.get('changes') or []:
		if change.get('uuid') == winner_uuid and change.get('eloRate') is not None:
			return change.get('eloRate')
	return None


def winner_splits_to_seconds_array(winner_splits: list[Dict[str, Any]], time: float) -> Optional[list[int]]:
	splits = []
	tracked_splits = {"story.enter_the_end", "story.follow_ender_eye", "projectelo.timeline.blind_travel", "nether.find_fortress", "nether.find_bastion", "story.enter_the_nether"}
	prev_split = time
	
	for split in winner_splits:
		if split.get("type") in tracked_splits:
			split_time = split.get("time_s")
			splits.append(prev_split - split_time)
			prev_split = split_time or prev_split
	# final segment from last tracked event to full completion time
	if len(splits)!=6:
		return
	splits.append(prev_split)
	splits.reverse()
	return splits

def elo_to_rank(elo: int) -> str:
	if(elo < 600): 
		return "COAL"
	if(elo < 900): 
		return "IRON"
	if(elo < 1200): 
		return "GOLD"
	if(elo < 1500): 
		return "EMERALD"
	if(elo < 2000): 
		return "DIAMOND"
	return "NETHERITE"

def seconds_to_minutes_and_seconds(seconds: float) -> str:
	minutes = math.floor(seconds / 60)
	seconds -= minutes * 60
	return f'{minutes}m {seconds:.2f}s'

def array_to_avg(nums: list) -> float:
	sum = 0
	for num in nums:
		sum+=num
	return sum / len(nums)

def array_to_sum(nums: list) -> float:
	sum = 0
	for num in nums:
		sum+=num
	return sum

def array_to_stdv(nums: list, avg: float) -> float:
	sum = 0
	for num in nums:
		sum += (num - avg) ** 2
	return math.sqrt(sum / len(nums))

def array_to_stats(nums: list) -> str:
	avg = array_to_avg(nums)
	return f'x̄ = {seconds_to_minutes_and_seconds(avg)} σ = {seconds_to_minutes_and_seconds(array_to_stdv(nums, avg))}'


def export_match_rows_to_csv(rows: list[Dict[str, Any]], filename: str) -> None:
	if not rows:
		print('No match rows available to export.')
		return
	fieldnames = list(rows[0].keys())
	with open(filename, 'w', newline='', encoding='utf-8') as csvfile:
		writer = csv.DictWriter(csvfile, fieldnames=fieldnames)
		writer.writeheader()
		for row in rows:
			writer.writerow(row)
	print(f'Exported {len(rows)} rows to {filename}')


def print_match_stats() -> None:
	# Simple demo: get only the last X match IDs first, then fetch details for those IDs.
	total = 10000
	print(f'Fetching the last {total} match IDs...')
	try:
		match_ids = get_recent_match_ids_paginated(total=total, per_page=100, match_type=2)
	except requests.HTTPError as e:
		print('Request failed:', e)
		return
	print(f'Fetched {len(match_ids)} match IDs: {match_ids}')
	data: Dict[str, Any] = {
		"COAL": {
			"count": 0,
			"forfeit_count": 0,
			"final_times": [],
			"splits": [],
			"overworld_splits":{
				"Village": [],
				"Desert Temple": [],
				"Shipwreck": [],
				"Buried Treasure": [],
				"Ruined Portal": []
			},
			"bastion_splits":{
				"Housing": [],
				"Treasure": [],
				"Bridge": [],
				"Stables": []
			}
			},
		"IRON": {
			"count": 0,
			"forfeit_count": 0,
			"final_times": [],
			"splits": [],
			"overworld_splits":{
				"Village": [],
				"Desert Temple": [],
				"Shipwreck": [],
				"Buried Treasure": [],
				"Ruined Portal": []
			},
			"bastion_splits":{
				"Housing": [],
				"Treasure": [],
				"Bridge": [],
				"Stables": []
			}
			},
		"GOLD": {
			"count": 0,
			"forfeit_count": 0,
			"final_times": [],
			"splits": [],
			"overworld_splits":{
				"Village": [],
				"Desert Temple": [],
				"Shipwreck": [],
				"Buried Treasure": [],
				"Ruined Portal": []
			},
			"bastion_splits":{
				"Housing": [],
				"Treasure": [],
				"Bridge": [],
				"Stables": []
			}
			},
		"EMERALD": {
			"count": 0,
			"forfeit_count": 0,
			"final_times": [],
			"splits": [],
			"overworld_splits":{
				"Village": [],
				"Desert Temple": [],
				"Shipwreck": [],
				"Buried Treasure": [],
				"Ruined Portal": []
			},
			"bastion_splits":{
				"Housing": [],
				"Treasure": [],
				"Bridge": [],
				"Stables": []
			}
			},
		"DIAMOND": {
			"count": 0,
			"forfeit_count": 0,
			"final_times": [],
			"splits": [],
			"overworld_splits":{
				"Village": [],
				"Desert Temple": [],
				"Shipwreck": [],
				"Buried Treasure": [],
				"Ruined Portal": []
			},
			"bastion_splits":{
				"Housing": [],
				"Treasure": [],
				"Bridge": [],
				"Stables": []
			}
			},
		"NETHERITE": {
			"count": 0,
			"forfeit_count": 0,
			"final_times": [],
			"splits": [],
			"overworld_splits":{
				"Village": [],
				"Desert Temple": [],
				"Shipwreck": [],
				"Buried Treasure": [],
				"Ruined Portal": []
			},
			"bastion_splits":{
				"Housing": [],
				"Treasure": [],
				"Bridge": [],
				"Stables": []
			}
			}
	}

	count = 0
	for match_id in match_ids:
		count += 1
		if count%401==400:
			print("waiting 10 minutes...")
			time.sleep(600) # wait 10 mins between sets of requests
		print(f'Fetching {count}/{total}')
		match = get_match_info(match_id)
		winner_elo = get_winner_match_elo(match)
		winner_splits = get_winner_timeline_events(match)
		seed = match.get('seed')
		overworld = seed.get('overworld')
		nether = seed.get('nether')
		forfeited = match.get("forfeited")
		decayed = match.get("decayed")
		completions = match.get("completions")
		if decayed:
			continue
		rank = 0
		if winner_elo:
			rank = elo_to_rank(winner_elo) 
		else: 
			if not match["players"][0]["eloRate"]:
				continue
			rank = elo_to_rank(match["players"][0]["eloRate"])
		data[rank]["count"] += 1
		if forfeited:
			data[rank]["forfeit_count"] += 1
		# print(f'match_id: {match_id}\nmatch: {match}')
		if(completions):
			splits_array = winner_splits_to_seconds_array(winner_splits, completions[0].get("time") / 1000.0)
			if splits_array: 
				data[rank]["final_times"].append(completions[0]["time"] / 1000.0)
				data[rank]["splits"].append(splits_array)
				data[rank]["overworld_splits"][overworld.replace("_", " ").title()].append(splits_array[0])
				data[rank]["bastion_splits"][nether.replace("_", " ").title()].append(splits_array[2])
				# print(f'splits_array: {splits_array}')
		
	# print(json.dumps(data, indent=2, ensure_ascii=False))

	# summary_data: list[Dict[str, Any]] = []

	for rank in data:
		print(rank + " -------")
		count = data.get(rank).get("count")
		print(f'	Count: {count}')
		ff_rate = data.get(rank).get("forfeit_count") / count * 100.0 if count > 0 else 0
		print(f'	Forfeit/Draw rate: {ff_rate:.2f}%\n')
		splits_arr = [[] for _ in range(7)]
		for splits in data.get(rank).get("splits"):
			for i in range(len(splits)):
				splits_arr[i].append(splits[i])
		if(splits_arr[0]):
			print(f'	Run: {array_to_stats(data[rank]["final_times"])}')
			print("\n	Splits: ")
			print(f'		Overworld: {array_to_stats(splits_arr[0])}')
			print(f'		Nether: {array_to_stats(splits_arr[1])}')
			print(f'		Bastion: {array_to_stats(splits_arr[2])}')
			print(f'		Fortress: {array_to_stats(splits_arr[3])}')
			print(f'		Blind: {array_to_stats(splits_arr[4])}')
			print(f'		Stronghold: {array_to_stats(splits_arr[5])}')
			print(f'		End: {array_to_stats(splits_arr[6])}')
			print("\n	Overworld Types: ")
			if data[rank]["overworld_splits"]["Village"]:
				print(f'		Village: {array_to_stats(data[rank]["overworld_splits"]["Village"])}')
			if data[rank]["overworld_splits"]["Desert Temple"]:
				print(f'		Desert Temple: {array_to_stats(data[rank]["overworld_splits"]["Desert Temple"])}')
			if data[rank]["overworld_splits"]["Shipwreck"]:
				print(f'		Shipwreck: {array_to_stats(data[rank]["overworld_splits"]["Shipwreck"])}')
			if data[rank]["overworld_splits"]["Buried Treasure"]:
				print(f'		Buried Treasure: {array_to_stats(data[rank]["overworld_splits"]["Buried Treasure"])}')
			if data[rank]["overworld_splits"]["Ruined Portal"]:
				print(f'		Ruined Portal: {array_to_stats(data[rank]["overworld_splits"]["Ruined Portal"])}')
			print("\n	Bastion Types: ")
			if data[rank]["bastion_splits"]["Housing"]:
				print(f'		Housing: {array_to_stats(data[rank]["bastion_splits"]["Housing"])}')
			if data[rank]["bastion_splits"]["Bridge"]:
				print(f'		Bridge: {array_to_stats(data[rank]["bastion_splits"]["Bridge"])}')
			if data[rank]["bastion_splits"]["Treasure"]:
				print(f'		Treasure: {array_to_stats(data[rank]["bastion_splits"]["Treasure"])}')
			if data[rank]["bastion_splits"]["Stables"]:
				print(f'		Stables: {array_to_stats(data[rank]["bastion_splits"]["Stables"])}')
			
		print("\n")

	# export_match_rows_to_csv()
			


def main() -> None:
	print_match_stats()


if __name__ == '__main__':
	main()