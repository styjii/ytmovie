FROM node:22-alpine
WORKDIR /app
COPY package*.json ./
RUN npm install
COPY . .
RUN npm run build
ENV DJANGO_URL=http://backend:8000
CMD ["npm", "run", "start", "--", "--port", "3000"]
