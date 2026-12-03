import requests

def main():
    weather_brief = get_weather()
    if weather_brief:
        daily = weather_brief["daily"]
        temp = daily["temperature_2m_mean"][0]
        rain = daily["precipitation_probability_mean"][0]
        print(f"Potheri: {temp}°C with a {rain}% chance of rain")
    else:
        print("Weather data is currently unavailable.")

    print("\n----Todays top stories----")

    stories = fetch_top_stories()
    if stories:
        for index, story in enumerate(stories, 1):
            url = story.get("url", "No external URL")
            print(f"Story {index}: {story.get('title')}\n   Url: {url}")
    else:
        print("Top stories are currently unavailable.")

        


def get_weather():
    params = {
        "latitude" : 12.82,
        "longitude" : 80.04,
        "daily" : ["temperature_2m_mean", "precipitation_probability_mean",],
        "forecast_days" : 1,
        "timezone" : "auto"
    }
    try:
        weather_response = requests.get(url="https://api.open-meteo.com/v1/forecast", params=params, timeout=10)
        weather_response.raise_for_status()
        return weather_response.json()

    except requests.exceptions.RequestException as err:
        print(f"Weather request failed: {err}")
        return None 


def fetch_top_stories():
    stories = []
    try:
        top_ids_response = requests.get("https://hacker-news.firebaseio.com/v0/topstories.json", timeout=10)
        top_ids_response.raise_for_status()
        top_ids = top_ids_response.json()

    except requests.exceptions.RequestException as err:
        print(f"Hacker News request failed: {err}")
        return None 

    
    for item_id in top_ids[:50]:
        try:
            item_url = f"https://hacker-news.firebaseio.com/v0/item/{item_id}.json"
            item_response = requests.get(item_url, timeout=15)
            item_response.raise_for_status()
            item = item_response.json()

        except requests.exceptions.RequestException as err:
            print(f"Hacker News request failed: {err}")
            continue

        if ( item
            and item.get("type") == "story"
            and not item.get("deleted")
            and not item.get("dead")):
            stories.append(item)

        if len(stories) == 5:
            break

    return stories
    
if __name__ == "__main__":
    main()