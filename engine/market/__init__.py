"""
The player market: what players are worth, contracts, free agency, auctions, drafts and loans.

  value.py        a player's worth (USD) in a league or a domestic game
  contracts.py    contract terms, seed contracts, central contracts, expiry, renewals, releases
  free_agency.py  offers and how players choose between them
  auction.py      English auctions: AI-only resolution and the live room
  draft.py        drafts: AI-only resolution and the live room
  league_market.py  a league's market cycle: retention, auction / draft / signing round, top-ups

Data: data/org/market.json (world.org_config["market"]).
"""
