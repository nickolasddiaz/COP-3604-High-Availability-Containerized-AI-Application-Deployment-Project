import sys
from flask import Flask, jsonify, render_template
from flasgger import Swagger
from config import DevelopmentConfig
from werkzeug.exceptions import HTTPException
import logging
from app.metrics import init_metrics


# Configure root logger to output to stdout/stderr
logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s] %(levelname)s in %(module)s: %(message)s",
    stream=sys.stdout
)

def create_app(config_class=DevelopmentConfig):
    app = Flask(__name__)
    app.config.from_object(config_class)

    app.config['SWAGGER'] = {
        'title': 'Tutor Chatbot',
        'version': '1.0.0',
        'openapi': '3.0.3'
    }

    swagger = Swagger(app)

    # Register Blueprints
    from app.blueprints.main import main_bp
    app.register_blueprint(main_bp)

    init_metrics(app) #Register Prometheus metrics
    
    # @app.errorhandler(Exception)
    # def handle_unexpected_error(error):
    #     if isinstance(e, HTTPException):
    #         return e
    #     app.logger.exception("Unhandled Exception occurred:")
    #     return jsonify({"error": "Internal Server Error"}), 500

    return app