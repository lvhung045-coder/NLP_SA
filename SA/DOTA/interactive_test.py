# -*- coding: utf-8 -*-
import os
import sys

# Thêm thư mục gốc vào path để import được config
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from predict_bert import BertPredictor

def main():
    print("=== BERT SENTIMENT INTERACTIVE TEST ===")
    print("Loading model, please wait...")
    
    try:
        predictor = BertPredictor()
    except Exception as e:
        print(f"Error loading model: {e}")
        return

    print("\nModel ready! Type your sentence to test sentiment.")
    print("Type 'exit' or 'quit' to stop.\n")

    while True:
        sentence = input("You: ").strip()
        
        if not sentence:
            continue
        if sentence.lower() in ['exit', 'quit']:
            break

        tag_sent, tag_emo, conf_sent, conf_emo = predictor.predict(sentence)
        
        print(f"Bot: Sắc thái  -> {tag_sent} ({conf_sent*100:.1f}%)")
        print(f"     Cảm xúc   -> {tag_emo} ({conf_emo*100:.1f}%)")
        print(f"Phản hồi: {predictor.get_response(sentence).strip()}")
        print("-" * 50)

if __name__ == "__main__":
    main()
