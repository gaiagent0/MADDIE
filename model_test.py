#!/usr/bin/env python3
"""
MADDIE Modell Teszt Script - Magyar nyelvű modellek összehasonlítása
Készült: 2026-06-05
"""

import json
import time
import httpx
from typing import Dict, List, Tuple

# Teszt promptok (magyar)
TEST_PROMPTS = [
    "Mi a véleményed a mesterséges intelligenciáról röviden?",
    "Melyik a legjobb magyar nyelvű AI modell vitához?",
    "Indokold meg, miért lenne jó egy magyar nyelvű debate rendszer."
]

# Modellek listája
MODELS = [
    {
        "name": "qwen2.5-7b-instruct-qnn-npu:2 (NPU)",
        "base_url": "http://localhost:5272/v1",
        "model_id": "qwen2.5-7b-instruct-qnn-npu:2",
        "timeout": 60
    },
    {
        "name": "qwen2.5-1.5b-instruct-qnn-npu:2 (NPU)",
        "base_url": "http://localhost:5272/v1",
        "model_id": "qwen2.5-1.5b-instruct-qnn-npu:2",
        "timeout": 60
    },
    {
        "name": "qwen2.5:7b (Ollama)",
        "base_url": "http://localhost:11434/v1",
        "model_id": "qwen2.5:7b",
        "timeout": 60
    },
    {
        "name": "qwen2.5:14b (Ollama)",
        "base_url": "http://localhost:11434/v1",
        "model_id": "qwen2.5:14b",
        "timeout": 90
    },
    {
        "name": "phi4-mini:latest (Ollama)",
        "base_url": "http://localhost:11434/v1",
        "model_id": "phi4-mini:latest",
        "timeout": 60
    },
    {
        "name": "llama3.2:3b (Ollama)",
        "base_url": "http://localhost:11434/v1",
        "model_id": "llama3.2:3b",
        "timeout": 60
    }
]

def test_model(model_config: Dict, prompt: str) -> Tuple[bool, str, float]:
    """Egy modell tesztelése egy prompttal"""
    url = f"{model_config['base_url']}/chat/completions"
    headers = {"Content-Type": "application/json"}
    payload = {
        "model": model_config["model_id"],
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": 200,
        "temperature": 0.7
    }
    
    start_time = time.time()
    try:
        with httpx.Client(timeout=model_config["timeout"]) as client:
            response = client.post(url, json=payload, headers=headers)
            response.raise_for_status()
            data = response.json()
            elapsed = time.time() - start_time
            
            # Válasz kinyerése
            if "choices" in data and len(data["choices"]) > 0:
                content = data["choices"][0]["message"]["content"]
                return True, content, elapsed
            else:
                return False, f"Nincs válasz: {data}", elapsed
                
    except Exception as e:
        elapsed = time.time() - start_time
        return False, f"Hiba: {str(e)}", elapsed

def rate_hungarian_quality(response: str) -> int:
    """Magyar nyelv minőségének értékelése (1-5)"""
    if not response or len(response) < 10:
        return 1
    
    # Egyszerű heurisztika: magyar szavak keresése
    hungarian_words = ["és", "vagy", "hogy", "ez", "az", "nem", "igen", "lehet", "kell"]
    score = sum(1 for word in hungarian_words if word in response.lower())
    
    # Ha van néhány magyar szó, akkor 3
    if score >= 3:
        return 4
    elif score > 0:
        return 3
    else:
        # Ellenőrizzük, hogy angol-e
        english_words = ["the", "is", "are", "and", "of", "to"]
        eng_score = sum(1 for word in english_words if word in response.lower())
        if eng_score > 2:
            return 2  # Angol, nem magyar
        return 1  # Nem felismerhető

def main():
    results = []
    
    print("🚀 MADDIE Modell Teszt Elindult...")
    print("=" * 80)
    
    for model in MODELS:
        print(f"\n📊 Modell: {model['name']}")
        print("-" * 60)
        
        model_results = {
            "model": model["name"],
            "prompts": []
        }
        
        for i, prompt in enumerate(TEST_PROMPTS, 1):
            print(f"  Prompt {i}/3: {prompt[:50]}...")
            success, response, elapsed = test_model(model, prompt)
            
            if success:
                quality = rate_hungarian_quality(response)
                result = {
                    "prompt": prompt,
                    "response": response[:200] + "..." if len(response) > 200 else response,
                    "time_sec": round(elapsed, 2),
                    "hungarian_quality": quality,
                    "success": True
                }
                print(f"    ✅ Siker ({elapsed:.2f} sec) - Minőség: {quality}/5")
            else:
                result = {
                    "prompt": prompt,
                    "response": response,
                    "time_sec": elapsed,
                    "hungarian_quality": 0,
                    "success": False
                }
                print(f"    ❌ Hiba: {response[:100]}")
            
            model_results["prompts"].append(result)
        
        results.append(model_results)
    
    # Eredmények mentése JSON-be
    output_file = "C:/Users/istva/MADDIE/model_test_results.json"
    with open(output_file, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)
    
    print("\n" + "=" * 80)
    print(f"✅ Teszt befejezve! Eredmények mentve: {output_file}")
    
    # Összehasonlító táblázat készítése
    print("\n📈 ÖSSZEHASONLÍTÓ TÁBLÁZAT:")
    print("-" * 80)
    print(f"{'Modell':<50} {'Átlag idő':<12} {'Átlag minőség':<15} {'Sikeres':<10}")
    print("-" * 80)
    
    for model_result in results:
        model_name = model_result["model"]
        prompts = model_result["prompts"]
        
        avg_time = sum(p["time_sec"] for p in prompts if p["success"]) / len(prompts) if any(p["success"] for p in prompts) else 0
        avg_quality = sum(p["hungarian_quality"] for p in prompts if p["success"]) / len(prompts) if any(p["success"] for p in prompts) else 0
        success_count = sum(1 for p in prompts if p["success"])
        
        print(f"{model_name:<50} {avg_time:<12.2f} {avg_quality:<15.2f} {success_count}/{len(prompts)}")
    
    print("=" * 80)

if __name__ == "__main__":
    main()