from fastapi import FastAPI, HTTPException
from nba_api.stats.endpoints import playercareerstats, commonallplayers, playergamelog, commonteamyears
import pandas as pd
import logging
import re

app = FastAPI(title="NBA Averages API")
CURRENT_SEASON = "2024-25"

custom_headers = {
    'Host': 'stats.nba.com',
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
    'Accept': 'application/json, text/plain, */*',
    'Accept-Language': 'en-US,en;q=0.5',
    'Referer': 'https://stats.nba.com/',
    'Origin': 'https://stats.nba.com/',
    'Connection': 'keep-alive',
}

# Carrega os jogadores uma vez para evitar expirar o timeout da NBA API em toda busca
_all_players_df = None

def get_all_players_cached():
    global _all_players_df
    if _all_players_df is None:
        try:
            _all_players_df = commonallplayers.CommonAllPlayers(headers=custom_headers, timeout=60).get_data_frames()[0]
        except Exception as e:
            logging.error(f"Erro ao carregar lista de jogadores: {e}")
            return pd.DataFrame()
    return _all_players_df

def get_player_averages(player_id: int):
    """ Busca as estatísticas médias do jogador na temporada mais recente. """
    career = playercareerstats.PlayerCareerStats(player_id=player_id, timeout=15, headers=custom_headers)
    career_df = career.get_data_frames()[0]

    if career_df.empty:
        raise HTTPException(status_code=404, detail="Nenhuma estatística encontrada para o jogador.")

    # Pegar sempre a temporada mais recente (última linha) em vez de hardcode
    latest_season = career_df.iloc[-1]
    current_season_id = latest_season["SEASON_ID"]

    # Obter o número de jogos jogados na temporada
    games_played = latest_season["GP"]
    if games_played == 0:
        raise HTTPException(status_code=404, detail="Jogador não jogou nenhum jogo nesta temporada.")

    return {
        "season": str(current_season_id),  # Converter para string
        "points": round(float(latest_season["PTS"]) / games_played, 2),  # Agora são médias por jogo
        "assists": round(float(latest_season["AST"]) / games_played, 2),
        "rebounds": round(float(latest_season["REB"]) / games_played, 2),
        "three_pointers_made": round(float(latest_season["FG3M"]) / games_played, 2)
    }

def get_player_id_by_name(player_name: str):
    """ Busca o ID do jogador pelo nome, retornando o ID se encontrado. Usa cache. """
    players = get_all_players_cached()
    if players.empty:
        return None
        
    players = players[players["DISPLAY_FIRST_LAST"].str.contains(player_name, case=False, na=False)]
    
    if players.empty:
        return None

    return int(players.iloc[0]["PERSON_ID"])


def get_team_abbreviation(team_id: int):
    """ Busca a abreviação do time pelo team_id. """
    try:
        teams = commonteamyears.CommonTeamYears().get_data_frames()[0]
        team = teams[teams["TEAM_ID"] == team_id]
        
        if team.empty:
            return None
        
        return team.iloc[0]["ABBREVIATION"]
    except Exception:
        return None


def extract_opponent(matchup: str):
    """ Extrai a abreviação do time adversário do campo MATCHUP (ex: "LAL @ GSW" -> "GSW", "LAL vs. GSW" -> "GSW"). """
    if pd.isna(matchup) or not isinstance(matchup, str):
        return None
    
    # O formato é geralmente "TEAM @ OPPONENT" (jogo fora) ou "TEAM vs. OPPONENT" (jogo em casa)
    # Extrair a abreviação do adversário (sempre o segundo time)
    match = re.search(r'@\s*([A-Z]{3})', matchup)
    if match:
        return match.group(1)
    
    match = re.search(r'vs\.\s*([A-Z]{3})', matchup)
    if match:
        return match.group(1)
    
    # Se não encontrar, tentar extrair a segunda abreviação de 3 letras
    matches = re.findall(r'([A-Z]{3})', matchup)
    if len(matches) >= 2:
        return matches[1]
    
    return None


@app.get("/player/{player_id}")
async def get_player_stats(player_id: int):
    """ Endpoint para buscar as médias de um jogador pelo ID na temporada 2024-25. """
    try:
        player_averages = get_player_averages(player_id)
        return {"player_id": player_id, "averages": player_averages}
    except Exception:
        # Se não encontrar pelo ID, retorna erro 404
        raise HTTPException(status_code=404, detail="Jogador não encontrado pelo ID.")


@app.get("/player/search/{player_name}")
async def get_player_stats_by_name(player_name: str):
    """ Endpoint para buscar as médias de um jogador pelo nome. """
    try:
        player_id = get_player_id_by_name(player_name)
        if player_id is None:
            raise HTTPException(status_code=404, detail=f"Jogador '{player_name}' não encontrado.")

        player_averages = get_player_averages(player_id)
        return {"player_id": player_id, "player_name": player_name, "averages": player_averages}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Erro ao buscar jogador: {str(e)}")
        
@app.get("/player/{player_id}/team/{team_id}/averages")
async def get_player_team_averages(player_id: int, team_id: int):
    """
    Retorna as médias de pontos, rebotes e assistências de um jogador (player_id)
    contra um time (team_id) nas temporadas 2023-24 e 2024-25.
    """
    seasons = ["2023-24", "2024-25"]
    results = {}
    
    team_abbr = get_team_abbreviation(team_id)
    if not team_abbr:
        raise HTTPException(status_code=404, detail="Time não encontrado para o team_id informado.")
    
    try:
        for season in seasons:
            # Obter o game log do jogador para a temporada
            game_log = playergamelog.PlayerGameLog(player_id=player_id, season=season)
            df = game_log.get_data_frames()[0]
            
            # Extrair o adversário a partir do campo MATCHUP
            df["OPPONENT"] = df["MATCHUP"].apply(extract_opponent)
            
            # Filtrar os jogos onde o adversário é o time desejado
            df_team = df[df["OPPONENT"] == team_abbr]
            
            if df_team.empty:
                averages = {"points": 0, "rebounds": 0, "assists": 0, "games": 0}
            else:
                averages = {
                    "points": round(df_team["PTS"].mean(), 2),
                    "rebounds": round(df_team["REB"].mean(), 2),
                    "assists": round(df_team["AST"].mean(), 2),
                    "games": int(df_team.shape[0])
                }
            results[season] = averages
        
        return {
            "player_id": player_id,
            "team_id": team_id,
            "team_abbreviation": team_abbr,
            "averages": results
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Erro ao processar os dados: {str(e)}")


@app.get("/player/{player_id}/enriched")
async def get_player_enriched_stats(player_id: int, opp_team_id: int = None):
    """
    Endpoint enriquecido: retorna médias da temporada + últimos 10 jogos (roll10)
    + médias contra o adversário (vs_avg) + contexto (minutos, jogos, back-to-back).
    """
    try:
        # 1. Season averages
        season_avg = get_player_averages(player_id)
        
        # 2. Game log for roll10 and context
        game_log = playergamelog.PlayerGameLog(player_id=player_id, season=CURRENT_SEASON)
        df = game_log.get_data_frames()[0]
        
        if df.empty:
            raise HTTPException(status_code=404, detail="Nenhum jogo encontrado na temporada atual.")
        
        games_played = len(df)
        avg_minutes = round(float(df["MIN"].astype(float).mean()), 1)
        
        # Last 10 games rolling average
        last_10 = df.head(10)  # Game log is ordered by most recent first
        roll10 = {
            "points": round(float(last_10["PTS"].mean()), 2),
            "rebounds": round(float(last_10["REB"].mean()), 2),
            "assists": round(float(last_10["AST"].mean()), 2),
        }
        
        # Back-to-back detection: check if last game was yesterday
        if len(df) >= 2:
            last_game_date = pd.to_datetime(df.iloc[0]["GAME_DATE"])
            prev_game_date = pd.to_datetime(df.iloc[1]["GAME_DATE"])
            is_b2b = (last_game_date - prev_game_date).days <= 1
        else:
            is_b2b = False
        
        # 3. Vs opponent averages (if provided)
        vs_avg = {"points": 0, "rebounds": 0, "assists": 0, "games": 0}
        if opp_team_id:
            team_abbr = get_team_abbreviation(opp_team_id)
            if team_abbr:
                df["OPPONENT"] = df["MATCHUP"].apply(extract_opponent)
                df_vs = df[df["OPPONENT"] == team_abbr]
                
                # Also check previous season
                try:
                    prev_log = playergamelog.PlayerGameLog(player_id=player_id, season="2023-24")
                    prev_df = prev_log.get_data_frames()[0]
                    prev_df["OPPONENT"] = prev_df["MATCHUP"].apply(extract_opponent)
                    df_vs = pd.concat([df_vs, prev_df[prev_df["OPPONENT"] == team_abbr]])
                except Exception:
                    pass
                
                if not df_vs.empty:
                    vs_avg = {
                        "points": round(float(df_vs["PTS"].mean()), 2),
                        "rebounds": round(float(df_vs["REB"].mean()), 2),
                        "assists": round(float(df_vs["AST"].mean()), 2),
                        "games": int(len(df_vs)),
                    }
        
        return {
            "player_id": player_id,
            "season_averages": season_avg,
            "roll10": roll10,
            "vs_avg": vs_avg,
            "context": {
                "games_played": games_played,
                "average_minutes": avg_minutes,
                "is_back_to_back": is_b2b,
            }
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Erro ao buscar dados enriquecidos: {str(e)}")