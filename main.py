from fastapi import FastAPI, HTTPException
from nba_api.stats.endpoints import playercareerstats, commonallplayers, boxscoreplayertrackv2
import pandas as pd
import logging

app = FastAPI()
logging.basicConfig(level=logging.INFO)

CURRENT_SEASON = "2024-25"  # Temporada atual


def get_player_averages(player_id: int):
    """ Busca as estatísticas médias do jogador na temporada atual. """
    career = playercareerstats.PlayerCareerStats(player_id=player_id)
    career_df = career.get_data_frames()[0]

    # Filtrar apenas a temporada atual
    current_season_stats = career_df[career_df["SEASON_ID"] == CURRENT_SEASON]

    if current_season_stats.empty:
        raise HTTPException(status_code=404, detail=f"Nenhuma estatística encontrada para a temporada {CURRENT_SEASON}")

    latest_season = current_season_stats.iloc[0]

    # Obter o número de jogos jogados na temporada
    games_played = latest_season["GP"]
    if games_played == 0:
        raise HTTPException(status_code=404, detail="Jogador não jogou nenhum jogo nesta temporada.")

    return {
        "season": str(latest_season["SEASON_ID"]),  # Converter para string
        "points": round(float(latest_season["PTS"]) / games_played, 2),  # Agora são médias por jogo
        "assists": round(float(latest_season["AST"]) / games_played, 2),
        "rebounds": round(float(latest_season["REB"]) / games_played, 2),
        "three_pointers_made": round(float(latest_season["FG3M"]) / games_played, 2)
    }


def get_player_id_by_name(player_name: str):
    """ Busca o ID do jogador pelo nome, retornando o ID se encontrado. """
    players = commonallplayers.CommonAllPlayers().get_data_frames()[0]
    players = players[players["DISPLAY_FIRST_LAST"].str.contains(player_name, case=False, na=False)]
    
    if players.empty:
        return None

    return int(players.iloc[0]["PERSON_ID"])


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