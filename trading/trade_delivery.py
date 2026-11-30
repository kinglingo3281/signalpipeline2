"""Optional HTTP delivery for formatted trade records."""
from datetime import datetime
import requests
def send_webhook(signals, webhook_url):
    """
    Send trade signals to a webhook
    
    Args:
        signals: List of formatted trade signal strings
        webhook_url: URL to send the webhook to
    
    Returns:
        Success status and response information
    """
    try:
        # Prepare the payload
        payload = {
            "signals": signals,
            "timestamp": datetime.now().isoformat(),
            "source": "analysis-pipeline",
            "type": "trade_signals"
        }
        
        # Send the webhook
        response = requests.post(
            webhook_url,
            json=payload,
            headers={
                "Content-Type": "application/json",
                "User-Agent": "AnalysisPipeline/1.0"
            },
            timeout=10
        )
        
        # Check if the request was successful
        if response.status_code == 200:
            print(f"Successfully sent {len(signals)} signals to webhook")
            return True, response.text
        else:
            print(f"Failed to send signals to webhook: {response.status_code}")
            return False, f"Status code: {response.status_code}, Response: {response.text}"
    
    except Exception as e:
        print(f"Error sending webhook: {e}")
        return False, str(e)

